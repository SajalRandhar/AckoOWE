"""Source-discovery tools. Each tool:
  * requires a `why` (the agent's stated reason, shown in the trace before the call runs),
  * checks the Source Atlas / query cache before spending BigQuery bytes,
  * returns a compact result for the model and a richer `display` for people
    (exact SQL, rows, bytes, cache hits, guardrail refusals).
"""
from __future__ import annotations

import re
import statistics
import time

from . import atlas
from .config import settings
from .guards import LAYER_SCORE, Denied, dataset_layer, human_bytes, is_pii

WHY = {"type": "string", "description": "One sentence: why this call, and what you expect to learn. Shown to the user."}


def _fn(name: str, desc: str, props: dict, required: list[str]) -> dict:
    return {"type": "function", "function": {"name": name, "description": desc, "parameters": {
        "type": "object", "properties": {"why": WHY, **props}, "required": ["why", *required]}}}


SCHEMAS = [
    _fn("set_plan", "Publish your investigation plan as a short checklist (3-8 steps). Call first.",
        {"steps": {"type": "array", "items": {"type": "string"}}}, ["steps"]),
    _fn("update_plan", "Mark a plan step in_progress / done / skipped, with a short note.",
        {"index": {"type": "integer"}, "status": {"type": "string", "enum": ["in_progress", "done", "skipped"]},
         "note": {"type": "string"}}, ["index", "status"]),
    _fn("atlas_search", "Search the Source Atlas (OWE's persistent catalog from earlier cases). Free. Always try first.",
        {"terms": {"type": "array", "items": {"type": "string"}},
         "kinds": {"type": "array", "items": {"type": "string", "enum": ["table", "event", "code"]}}}, ["terms"]),
    _fn("warehouse_find_tables", "Find BigQuery tables whose NAME matches a regex, across all datasets (~10 MB). "
        "Noise datasets (temp, test, dev, uat, backups) are excluded. Results are ranked silver/gold first.",
        {"pattern": {"type": "string", "description": "lowercase RE2 regex on table name, e.g. 'kyc_(request|status)'"}},
        ["pattern"]),
    _fn("warehouse_find_columns", "Find columns whose NAME matches a regex across all datasets (~10 MB). Use for "
        "status / state / timestamp columns, e.g. 'kyc_status|kyc_state'.",
        {"pattern": {"type": "string"}, "dataset_pattern": {"type": "string", "description": "optional regex on dataset"}},
        ["pattern"]),
    _fn("warehouse_describe_table", "Schema of one table: partition column, keys, time and status columns, PII "
        "columns, row count, last modified. Served from the Atlas when fresh.",
        {"table": {"type": "string", "description": "dataset.table"},
         "focus": {"type": "string", "description": "optional regex to list matching columns of a wide table"}},
        ["table"]),
    _fn("warehouse_profile_column", "Top values (status vocabulary) of one low-cardinality column over the last N "
        "days, partition-filtered and dry-run first. Refuses PII columns.",
        {"table": {"type": "string"}, "column": {"type": "string"}, "days": {"type": "integer", "default": 7}},
        ["table", "column"]),
    _fn("warehouse_freshness", "Latest value of a timestamp column and 7-day row count: is the source live?",
        {"table": {"type": "string"}, "column": {"type": "string"}}, ["table", "column"]),
    _fn("warehouse_table_usage", "How many people/queries read these tables in the last 7 days (trust signal). "
        "Costs ~2 GB: call ONCE near the end with all candidate tables.",
        {"tables": {"type": "array", "items": {"type": "string"}}}, ["tables"]),
    _fn("events_search", "Find frontend/product-analytics events (Segment warehouse in BigQuery; Amplitude and "
        "Segment tracking plans when configured) whose name matches a regex.",
        {"pattern": {"type": "string"}, "include_non_prod": {"type": "boolean", "default": False}}, ["pattern"]),
    _fn("event_volume", "Daily counts for one Segment event table over N days (0 bytes). Flags drops.",
        {"event": {"type": "string", "description": "sg_dataset.event_table"}, "days": {"type": "integer", "default": 14}},
        ["event"]),
    _fn("code_search", "Search source code (local clones and/or GitHub org) to reverse-engineer where a state is "
        "written or an event is emitted. Regex for local; plain words for GitHub.",
        {"query": {"type": "string"}, "repo": {"type": "string"}}, ["query"]),
    _fn("code_read", "Read lines of one file found by code_search.",
        {"repo": {"type": "string"}, "path": {"type": "string"}, "start": {"type": "integer"}, "end": {"type": "integer"}},
        ["repo", "path"]),
    _fn("record_source", "Record a source that proves (or helps prove) a journey state. Saved to the case source map "
        "AND the Source Atlas for future cases. Cite the trace steps that are your evidence.",
        {"state": {"type": "string", "description": "journey state, e.g. 'kyc.verified'"},
         "kind": {"type": "string", "enum": ["table", "event", "code"]},
         "ref": {"type": "string", "description": "dataset.table | sg_dataset.event | repo/path"},
         "how": {"type": "string", "description": "the exact condition, e.g. status = 'VERIFIED' on kyc_request_flat.updated_at"},
         "key": {"type": "string", "description": "join key to the customer/order, e.g. proposal_id"},
         "confidence": {"type": "number", "description": "0-1"},
         "evidence_steps": {"type": "array", "items": {"type": "integer"}, "description": "trace step numbers"},
         "description": {"type": "string", "description": "one-line description of the source for the Atlas"},
         "tags": {"type": "array", "items": {"type": "string"}},
         "caveats": {"type": "array", "items": {"type": "string"}}},
        ["state", "kind", "ref", "how", "confidence", "evidence_steps"]),
    _fn("record_gap", "Record a journey state that has no trustworthy source yet, what you tried, and a suggestion.",
        {"state": {"type": "string"}, "missing": {"type": "string"}, "tried": {"type": "string"},
         "suggestion": {"type": "string"}}, ["state", "missing"]),
    _fn("ask_user", "Ask the reporter a question. Non-blocking: keep working; answers arrive as user messages.",
        {"question": {"type": "string"}, "blocking": {"type": "boolean", "default": False}}, ["question"]),
    _fn("finish", "End discovery with a summary for the Journey Mapping Agent.",
        {"summary": {"type": "string"}, "next_steps": {"type": "array", "items": {"type": "string"}}}, ["summary"]),
]

# Runtime grant each tool needs; the skill's SKILL.md `tools:` list must contain it (enforced in discovery.call_tool).
GRANTS = {
    "set_plan": None, "update_plan": None, "finish": None,
    "atlas_search": "atlas.read", "warehouse_find_tables": "warehouse.metadata", "warehouse_find_columns": "warehouse.metadata",
    "warehouse_describe_table": "warehouse.metadata", "warehouse_profile_column": "warehouse.aggregate",
    "warehouse_freshness": "warehouse.aggregate", "warehouse_table_usage": "warehouse.usage",
    "events_search": "events.catalog", "event_volume": "events.catalog", "code_search": "git.read", "code_read": "git.read",
    "record_source": "sourcemap.write", "record_gap": "sourcemap.write", "ask_user": "reporter.ask",
}

TOOL_LABELS = {
    "set_plan": "Plan", "update_plan": "Plan", "atlas_search": "Atlas", "warehouse_find_tables": "BigQuery",
    "warehouse_find_columns": "BigQuery", "warehouse_describe_table": "BigQuery", "warehouse_profile_column": "BigQuery",
    "warehouse_freshness": "BigQuery", "warehouse_table_usage": "BigQuery", "events_search": "Events",
    "event_volume": "Events", "code_search": "Code", "code_read": "Code", "record_source": "Source map",
    "record_gap": "Gap", "ask_user": "Question", "finish": "Finish",
}

TIME_COL = re.compile(r"(_at|_on|_time|_ts|timestamp|_date|^date$|created|updated)$", re.I)
STATUS_COL = re.compile(r"(status|state|stage|step|outcome|result|event_type|event_name|action|type)$", re.I)
META_BYTES = 10 * 1024**2   # BigQuery bills metadata queries at a 10 MB minimum
KEY_COL = re.compile(r"(^id$|_id$|_no$|_number$|order_id|proposal|policy_number|ref(erence)?$)", re.I)


class ToolContext:
    def __init__(self, case, warehouse, code, events):
        self.case, self.wh, self.code, self.events = case, warehouse, code, events

    @property
    def cid(self) -> str:
        return self.case.id


def _rank_tables(rows: list[dict], pattern: str) -> list[dict]:
    rx = re.compile(pattern, re.I)
    for r in rows:
        layer = dataset_layer(r["dataset"])
        exact = 2 if rx.fullmatch(r["table"]) else 0
        prod = 1 if "prod" in r["dataset"].lower() else 0
        r["layer"] = layer
        r["score"] = LAYER_SCORE.get(layer, 1) + exact + prod - (1 if re.search(r"_\d{6,8}$", r["table"]) else 0)
    return sorted(rows, key=lambda r: -r["score"])


def _cached_query(ctx: ToolContext, key: str, fn):
    hit = atlas.cache_get(key)
    if hit:
        ctx.case.data["stats"]["atlas_hits"] += 1
        return hit["rows"], hit["sql"], 0, True
    res = fn()
    atlas.cache_put(key, {"rows": res.rows, "sql": res.sql})
    return res.rows, res.sql, res.bytes_billed, False


def _columns(ctx: ToolContext, table: str) -> tuple[list[dict], dict, dict]:
    """Columns of a table, from the Atlas when fresh, else live (and written back)."""
    entry = atlas.load("table", table)
    if entry and entry["facts"].get("columns") and atlas.freshness(entry)["fresh"]:
        ctx.case.data["stats"]["atlas_hits"] += 1
        return entry["facts"]["columns"], entry["facts"], {"atlas": "hit", "sql": None, "bytes": 0}
    res = ctx.wh.describe(table)
    if not res.rows:
        raise Denied(f"{table} not found (or no permission to read its metadata)")
    info = ctx.wh.table_info(table)
    cols = [{"column": r["column"], "type": r["data_type"], "partition": bool(r["is_partition"]),
             "cluster": r.get("cluster_pos"), "pii": r["pii"], "description": r.get("description")} for r in res.rows]
    names = [c["column"] for c in cols]
    facts = {
        "columns": cols,
        "partition_column": next((c["column"] for c in cols if c["partition"]), None),
        "clustering": [c["column"] for c in sorted(cols, key=lambda c: c["cluster"] or 99) if c["cluster"]],
        "time_columns": [n for n in names if TIME_COL.search(n)][:25],
        "status_columns": [n for n in names if STATUS_COL.search(n) and not is_pii(n)][:25],
        "key_columns": [n for n in names if KEY_COL.search(n) and not is_pii(n)][:25],
        "pii_columns": [n for n in names if is_pii(n)],
        "row_count": info.get("row_count"), "size_gb": info.get("size_gb"),
        "last_modified": info.get("last_modified"),
    }
    ds = table.split(".")[-2]
    atlas.upsert("table", table, facts=facts, case=ctx.cid, layer=dataset_layer(ds),
                 evidence={"what": "schema", "sql": res.sql})
    return cols, facts, {"atlas": "miss → saved", "sql": res.sql, "bytes": res.bytes_billed}


# ----------------------------------------------------------------------------------------
def run_tool(ctx: ToolContext, name: str, args: dict, step: int) -> tuple[dict, dict]:
    """Returns (result_for_model, display_for_people). Raises Denied for guardrail refusals."""
    a = args or {}
    case = ctx.case

    if name == "set_plan":
        case.data["plan"] = [{"text": s, "status": "pending", "note": ""} for s in a.get("steps", [])][:10]
        case.save()
        return {"ok": True, "plan": [p["text"] for p in case.data["plan"]]}, {"summary": f"{len(case.data['plan'])} steps",
                                                                            "plan": case.data["plan"]}

    if name == "update_plan":
        i = int(a.get("index", 0))
        if not 0 <= i < len(case.data["plan"]):
            raise Denied(f"no plan step {i}")
        case.data["plan"][i].update(status=a.get("status", "done"), note=a.get("note", ""))
        case.save()
        return {"ok": True}, {"summary": f"step {i + 1} → {a.get('status')}", "plan": case.data["plan"]}

    if name == "atlas_search":
        hits = atlas.search(a.get("terms", []), a.get("kinds"))
        case.data["stats"]["atlas_hits"] += len(hits)
        fresh = sum(1 for h in hits if h["freshness"]["fresh"])
        return ({"hits": hits[:15], "note": "fresh entries can be reused without querying; stale ones need re-verification"},
                {"summary": f"{len(hits)} known sources ({fresh} fresh)" if hits else "nothing in the Atlas yet",
                 "atlas": hits[:15], "origin": "atlas" if hits else None, "cost": {"bytes": 0}})

    if name == "warehouse_find_tables":
        pat = a["pattern"]
        rows, sql, billed, cached = _cached_query(ctx, f"tables:{pat.lower()}", lambda: ctx.wh.find_tables(pat))
        ranked = _rank_tables([dict(r) for r in rows], pat.lower())
        # Row counts / freshness for the top candidates: per-dataset __TABLES__, 0 bytes.
        top = [r for r in ranked if r["layer"] != "frontend-events"][:12]
        by_ds: dict[str, list] = {}
        for r in top:
            by_ds.setdefault(r["dataset"], []).append(r["table"])
        for ds, names in list(by_ds.items())[:6]:
            try:
                meta, _, b2, _ = _cached_query(ctx, f"dstables:{ds}:{','.join(sorted(names))}",
                                               lambda ds=ds, names=names: ctx.wh.dataset_tables(ds, names))
                billed += b2
                m = {x["table"]: x for x in meta}
                for r in top:
                    if r["dataset"] == ds and r["table"] in m:
                        r.update(row_count=m[r["table"]].get("row_count"), last_modified=m[r["table"]].get("last_modified"))
            except Denied:
                pass
        shown = ranked[:30]
        return ({"tables": [{k: r.get(k) for k in ("dataset", "table", "layer", "row_count", "last_modified")}
                            for r in shown], "total_matches": len(ranked)},
                {"summary": f"{len(ranked)} tables match{' (cache)' if cached else ''}", "sql": sql,
                 "table": {"columns": ["dataset", "table", "layer", "row_count", "last_modified"], "rows": shown[:25]},
                 "origin": "cache" if cached else "bigquery",
                 "cost": {"bytes": billed, "cached": cached, "saved": META_BYTES if cached else 0}})

    if name == "warehouse_find_columns":
        pat, dsp = a["pattern"], a.get("dataset_pattern")
        rows, sql, billed, cached = _cached_query(ctx, f"cols:{pat.lower()}:{dsp}",
                                                  lambda: ctx.wh.find_columns(pat, dsp))
        for r in rows:
            r["layer"] = dataset_layer(r["dataset"])
            r["score"] = LAYER_SCORE.get(r["layer"], 1) + (1 if "prod" in r["dataset"] else 0)
        rows = sorted(rows, key=lambda r: -r["score"])
        return ({"columns": [{k: r[k] for k in ("dataset", "table", "column", "data_type", "layer")} for r in rows[:50]],
                 "total_matches": len(rows)},
                {"summary": f"{len(rows)} columns match{' (cache)' if cached else ''}", "sql": sql,
                 "table": {"columns": ["dataset", "table", "column", "data_type", "layer"], "rows": rows[:25]},
                 "origin": "cache" if cached else "bigquery",
                 "cost": {"bytes": billed, "cached": cached, "saved": META_BYTES if cached else 0}})

    if name == "warehouse_describe_table":
        table = a["table"]
        cols, facts, meta = _columns(ctx, table)
        focus = a.get("focus")
        listed = cols
        if focus:
            rx = re.compile(focus, re.I)
            listed = [c for c in cols if rx.search(c["column"])]
        elif len(cols) > 60:
            keep = set(facts["time_columns"] + facts["status_columns"] + facts["key_columns"])
            listed = [c for c in cols if c["column"] in keep or c["partition"]]
        result = {"table": table, "total_columns": len(cols), "partition_column": facts.get("partition_column"),
                  "clustering": facts.get("clustering"), "row_count": facts.get("row_count"),
                  "last_modified": facts.get("last_modified"), "key_columns": facts.get("key_columns"),
                  "status_columns": facts.get("status_columns"), "time_columns": facts.get("time_columns"),
                  "pii_columns_never_sampled": facts.get("pii_columns"),
                  "columns": [{"name": c["column"], "type": c["type"]} for c in listed[:80]],
                  "from_atlas": meta["atlas"] == "hit"}
        return result, {"summary": f"{len(cols)} columns · partition {facts.get('partition_column') or 'none'} · "
                                   f"{facts.get('row_count') or '?'} rows" + (" · from Atlas" if meta["atlas"] == "hit" else ""),
                        "sql": meta["sql"], "schema": listed[:80], "facts": {k: facts.get(k) for k in (
                            "partition_column", "row_count", "last_modified", "key_columns", "status_columns",
                            "time_columns", "pii_columns")},
                        "origin": "atlas" if meta["atlas"] == "hit" else "bigquery",
                        "cost": {"bytes": meta["bytes"], "atlas": meta["atlas"],
                                 "saved": META_BYTES if meta["atlas"] == "hit" else 0}}

    if name == "warehouse_profile_column":
        table, column, days = a["table"], a["column"], int(a.get("days") or 7)
        entry = atlas.load("table", table)
        sv = (entry or {}).get("facts", {}).get("status_values", {})
        if entry and column in sv and atlas.freshness(entry)["fresh"]:
            case.data["stats"]["atlas_hits"] += 1
            vals = sv[column]
            return ({"values": vals, "from_atlas": True},
                    {"summary": f"{len(vals)} values · from Atlas", "table": {"columns": ["value", "n"], "rows": vals},
                     "origin": "atlas",
                     "cost": {"bytes": 0, "atlas": "hit", "saved": (entry["facts"].get("profile_bytes") or {}).get(column, META_BYTES)}})
        cols, _, _ = _columns(ctx, table)
        cols_bq = [{"column": c["column"], "data_type": c["type"], "is_partition": c["partition"]} for c in cols]
        res = ctx.wh.profile_column(table, column, days, cols_bq)
        vals = [{"value": r["value"], "n": r["n"]} for r in res.rows]
        pb = (entry or {}).get("facts", {}).get("profile_bytes") or {}
        atlas.upsert("table", table, facts={"status_values": {**sv, column: vals},
                                            "profile_bytes": {**pb, column: res.bytes_billed}}, case=ctx.cid,
                     evidence={"what": f"profile {column}", "sql": res.sql})
        return ({"values": vals, "days": days, "notes": res.notes},
                {"summary": f"{len(vals)} distinct values over {days} days", "sql": res.sql,
                 "table": {"columns": ["value", "n"], "rows": vals},
                 "origin": "bigquery",
                 "cost": {"bytes": res.bytes_billed, "estimated": res.estimated_bytes, "atlas": "saved"},
                 "notes": res.notes})

    if name == "warehouse_freshness":
        table, column = a["table"], a["column"]
        cols, _, _ = _columns(ctx, table)
        cols_bq = [{"column": c["column"], "data_type": c["type"], "is_partition": c["partition"]} for c in cols]
        res = ctx.wh.freshness(table, column, cols_bq)
        row = res.rows[0] if res.rows else {}
        atlas.upsert("table", table, facts={"latest_event": str(row.get("latest")), "rows_7d": row.get("rows_7d"),
                                            "freshness_column": column}, case=ctx.cid,
                     evidence={"what": "freshness", "sql": res.sql})
        return ({"latest": str(row.get("latest")), "rows_7d": row.get("rows_7d")},
                {"summary": f"latest {row.get('latest')} · {row.get('rows_7d')} rows in 7 d", "sql": res.sql,
                 "origin": "bigquery",
                 "cost": {"bytes": res.bytes_billed, "estimated": res.estimated_bytes}})

    if name == "warehouse_table_usage":
        tables = [t for t in a.get("tables", []) if t][:25]
        res = ctx.wh.usage(tables)
        for r in res.rows:
            atlas.upsert("table", r["table"], case=ctx.cid, usage={"readers_7d": r["readers"], "queries_7d": r["queries"],
                                                                   "last_read": str(r["last_read"])})
        return ({"usage": res.rows},
                {"summary": f"usage for {len(tables)} tables", "sql": res.sql, "origin": "bigquery",
                 "table": {"columns": ["table", "readers", "queries", "last_read"], "rows": res.rows},
                 "cost": {"bytes": res.bytes_billed, "estimated": res.estimated_bytes}})

    if name == "events_search":
        out = ctx.events.search(a["pattern"], prod_only=not a.get("include_non_prod"))
        n = len(out["warehouse"]) + len(out["amplitude"]) + len(out["segment_plan"])
        return ({k: out[k][:40] for k in ("warehouse", "amplitude", "segment_plan")} | {"notes": out["notes"]},
                {"summary": f"{n} events across {', '.join(out['searched'])}", "sql": out["sql"],
                 "events": out, "origin": "events", "cost": {"bytes": out["bytes"]}, "notes": out["notes"]})

    if name == "event_volume":
        ref, days = a["event"], int(a.get("days") or 14)
        res = ctx.wh.event_volume(ref, days)
        series = [{"day": str(r["day"]), "events": r["events"]} for r in res.rows]
        full = series[:-1] if len(series) > 1 else series     # today is partial
        flag = None
        if len(full) >= 4:
            base = statistics.mean(x["events"] for x in full[:-1])
            last = full[-1]["events"]
            if base and last < 0.6 * base:
                flag = f"last full day {last} is {100 - round(100 * last / base)}% below the {len(full) - 1}-day mean {round(base)}"
        avg = round(statistics.mean(x["events"] for x in full)) if full else 0
        atlas.upsert("event", ref, facts={"daily_volume_avg": avg, "latest_day": series[-1]["day"] if series else None},
                     case=ctx.cid, layer="frontend-events", evidence={"what": "daily volume", "sql": res.sql})
        return ({"series": series, "avg_per_day": avg, "drop_flag": flag},
                {"summary": f"avg {avg}/day over {len(full)} full days" + (f" · ⚠ {flag}" if flag else ""),
                 "sql": res.sql, "series": series, "origin": "events", "cost": {"bytes": res.bytes_billed}})

    if name == "code_search":
        out = ctx.code.search(a["query"], a.get("repo"))
        return ({"hits": out["hits"], "searched": out["searched"], "notes": out["notes"]},
                {"summary": f"{len(out['hits'])} hits in {', '.join(out['searched'])}", "code_hits": out["hits"],
                 "origin": "code",
                 "notes": out["notes"]})

    if name == "code_read":
        out = ctx.code.read(a["repo"], a["path"], a.get("start") or 1, a.get("end"))
        return ({"path": f"{out['repo']}/{out['path']}", "lines": out["lines"], "total_lines": out["total_lines"]},
                {"summary": f"{out['repo']}/{out['path']} lines {out['start']}–{out['end']}", "code": out,
                                  "origin": "code"})

    if name == "record_source":
        kind, ref, state = a["kind"], a["ref"].strip("`"), a["state"]
        conf = max(0.0, min(1.0, float(a.get("confidence", 0.5))))
        item = {"state": state, "kind": kind, "ref": ref, "how": a.get("how", ""), "key": a.get("key"),
                "confidence": conf, "evidence_steps": a.get("evidence_steps", []), "why": a.get("why"),
                "description": a.get("description"), "caveats": a.get("caveats", []), "step": step}
        sm = [x for x in case.data["source_map"] if not (x["state"] == state and x["ref"] == ref)]
        case.data["source_map"] = sm + [item]
        p = case.data.get("problem") or {}
        atlas.upsert(kind, ref, case=ctx.cid, status="candidate", description=a.get("description"),
                     tags=a.get("tags", []), lob=[p["lob"]] if p.get("lob") else [], caveats=a.get("caveats", []),
                     proves=[{"state": state, "how": a.get("how"), "key": a.get("key"), "confidence": conf}],
                     evidence={"what": f"proves {state}", "steps": a.get("evidence_steps", [])})
        case.save()
        return {"ok": True, "saved_to_atlas": f"{kind}:{ref}"}, {"summary": f"{state} ← {ref} ({round(conf * 100)}%)",
                                                                 "source": item}

    if name == "record_gap":
        gap = {k: a.get(k) for k in ("state", "missing", "tried", "suggestion")} | {"step": step}
        case.data["gaps"] = [g for g in case.data["gaps"] if g["state"] != gap["state"]] + [gap]
        case.save()
        return {"ok": True}, {"summary": f"gap: {gap['state']}", "gap": gap}

    if name == "ask_user":
        q = {"question": a["question"], "why": a.get("why"), "blocking": bool(a.get("blocking")), "step": step,
             "answered": False}
        case.data["questions"].append(q)
        case.save()
        return ({"ok": True, "note": "question shown to the reporter; continue with what you have"},
                {"summary": a["question"], "question": q})

    if name == "finish":
        return {"ok": True}, {"summary": "discovery complete", "final": a}

    raise Denied(f"unknown tool {name}")
