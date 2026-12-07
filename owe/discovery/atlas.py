"""Source Atlas: OWE's persistent, shareable catalog of discovered sources.

Layout (git-friendly: one small JSON file per source, stable key order, generated index):

    atlas/
      README.md                       generated overview, safe to commit
      index.json                      generated lookup index (id, kind, ref, tags, states, status, freshness)
      sources/
        tables/<dataset>/<table>.json
        events/<dataset>/<event>.json
        code/<repo>/<path__slug>.json
      journeys/<lob>/<journey>.json   state -> sources bindings, written at the end of a case
      .cache/queries/<sha>.json       raw metadata query cache (TTL 24 h; not curated; gitignored)

Point OWE_ATLAS_DIR at a clone of a shared repo so the whole team reads and grows one Atlas.

Trust ladder: observed (agent saw facts) -> candidate (agent says it proves a state, with evidence)
-> endorsed (a person confirmed) ; deprecated (a person retired it, with a reason).
Each entry carries TTLs; a fresh entry is served without touching BigQuery, a stale one is
re-verified and its history kept.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time
from pathlib import Path

from .config import REPO

ATLAS_DIR = Path(os.environ.get("OWE_ATLAS_DIR") or (REPO / "atlas")).expanduser()
SCHEMA_VERSION = 1
TTL_DAYS = {"table": 7, "event": 3, "code": 30, "api": 14}
QUERY_TTL_S = 24 * 3600
STATUS_ORDER = ["observed", "candidate", "endorsed", "deprecated"]
_lock = threading.RLock()


def _now() -> float:
    return time.time()


def _iso(ts: float | None) -> str | None:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts)) if ts else None


def _parse_iso(s: str | None) -> float | None:
    if not s:
        return None
    try:
        import calendar
        return calendar.timegm(time.strptime(s, "%Y-%m-%dT%H:%M:%SZ"))
    except ValueError:
        return None


def _slug(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.\-]+", "__", s).strip("_")[:150] or "x"


def entry_id(kind: str, ref: str) -> str:
    return f"{kind}:{ref}"


def _path_for(kind: str, ref: str) -> Path:
    if kind == "code":
        repo, _, path = ref.partition("/")
        return ATLAS_DIR / "sources" / "code" / _slug(repo) / f"{_slug(path)}.json"
    head, _, tail = ref.partition(".")
    folder = {"table": "tables", "event": "events", "api": "apis"}.get(kind, kind)
    return ATLAS_DIR / "sources" / folder / _slug(head) / f"{_slug(tail or head)}.json"


def new_entry(kind: str, ref: str) -> dict:
    now = _iso(_now())
    return {
        "schema_version": SCHEMA_VERSION, "id": entry_id(kind, ref), "kind": kind, "ref": ref,
        "title": ref.split(".")[-1].replace("_", " "), "description": "", "lob": [], "tags": [],
        "layer": None, "status": "observed",
        "proves": [],            # [{state, how, confidence, case, at}]
        "facts": {},             # columns, partition_column, row_count, last_modified, status_values, freshness...
        "usage": {},             # readers_7d, queries_7d, last_read
        "caveats": [],
        "owners": [],
        "comments": [],          # [{by, at, text}]
        "provenance": {"first_seen": now, "last_verified": now, "verified_by": "source-discovery agent",
                       "cases": [], "evidence": []},
        "ttl_days": TTL_DAYS.get(kind, 7),
        "history": [],           # [{at, by, change}]
    }


def load(kind: str, ref: str) -> dict | None:
    p = _path_for(kind, ref)
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text())
    except json.JSONDecodeError:
        return None


def save(entry: dict) -> dict:
    with _lock:
        p = _path_for(entry["kind"], entry["ref"])
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(entry, indent=2, sort_keys=False, default=str) + "\n")
        tmp.replace(p)
        _write_index()
    return entry


def freshness(entry: dict) -> dict:
    last = _parse_iso(entry.get("provenance", {}).get("last_verified"))
    age_days = (_now() - last) / 86400 if last else None
    ttl = entry.get("ttl_days", 7)
    return {"age_days": round(age_days, 1) if age_days is not None else None,
            "fresh": age_days is not None and age_days <= ttl, "ttl_days": ttl}


def upsert(kind: str, ref: str, *, facts: dict | None = None, case: str | None = None,
           evidence: dict | None = None, by: str = "source-discovery agent", **fields) -> dict:
    """Merge new knowledge into an entry. Facts are merged key by key; lists are unioned."""
    with _lock:
        e = load(kind, ref) or new_entry(kind, ref)
        changes = []
        if facts:
            for k, v in facts.items():
                if v is not None and e["facts"].get(k) != v:
                    e["facts"][k] = v
                    changes.append(f"facts.{k}")
        for k, v in fields.items():
            if v in (None, "", []):
                continue
            if k in {"tags", "lob", "caveats", "owners"}:
                merged = sorted(set(e.get(k, [])) | set(v if isinstance(v, list) else [v]))
                if merged != e.get(k):
                    e[k], _ = merged, changes.append(k)
            elif k == "status":
                if STATUS_ORDER.index(v) > STATUS_ORDER.index(e.get("status", "observed")) or v == "deprecated":
                    e["status"], _ = v, changes.append(f"status→{v}")
            elif k == "proves":
                for pr in v if isinstance(v, list) else [v]:
                    pr = {**pr, "case": case, "at": _iso(_now())}
                    e["proves"] = [x for x in e["proves"] if x.get("state") != pr.get("state")] + [pr]
                    changes.append(f"proves {pr.get('state')}")
            elif e.get(k) != v:
                e[k] = v
                changes.append(k)
        prov = e["provenance"]
        prov["last_verified"], prov["verified_by"] = _iso(_now()), by
        if case and case not in prov["cases"]:
            prov["cases"] = (prov["cases"] + [case])[-30:]
        if evidence:
            prov["evidence"] = (prov["evidence"] + [{**evidence, "at": _iso(_now()), "case": case}])[-12:]
        if changes:
            e["history"] = (e["history"] + [{"at": _iso(_now()), "by": by, "change": ", ".join(changes)[:300]}])[-50:]
        return save(e)


def comment(eid: str, text: str, by: str) -> dict:
    kind, _, ref = eid.partition(":")
    e = load(kind, ref)
    if not e:
        raise KeyError(eid)
    e["comments"].append({"by": by, "at": _iso(_now()), "text": text[:2000]})
    e["history"].append({"at": _iso(_now()), "by": by, "change": "comment"})
    return save(e)


def set_status(eid: str, status: str, by: str, reason: str = "") -> dict:
    kind, _, ref = eid.partition(":")
    e = load(kind, ref)
    if not e or status not in STATUS_ORDER:
        raise KeyError(eid)
    e["status"] = status
    if status == "endorsed" and by not in e["owners"]:
        e["owners"].append(by)
    e["history"].append({"at": _iso(_now()), "by": by, "change": f"status→{status}" + (f": {reason}" if reason else "")})
    if reason:
        e["comments"].append({"by": by, "at": _iso(_now()), "text": f"[{status}] {reason}"})
    return save(e)


def all_entries() -> list[dict]:
    out = []
    root = ATLAS_DIR / "sources"
    if not root.exists():
        return out
    for p in sorted(root.rglob("*.json")):
        try:
            out.append(json.loads(p.read_text()))
        except json.JSONDecodeError:
            continue
    return out


def search(terms: list[str], kinds: list[str] | None = None, limit: int = 30) -> list[dict]:
    """Rank entries by how many terms hit id/title/description/tags/states/columns."""
    terms = [t.lower() for t in terms if t and t.strip()]
    scored = []
    for e in all_entries():
        if kinds and e["kind"] not in kinds:
            continue
        hay_main = " ".join([e["ref"], e.get("title", ""), e.get("description", ""), " ".join(e.get("tags", [])),
                             " ".join(p.get("state", "") for p in e.get("proves", []))]).lower()
        cols = " ".join(c.get("column", "") for c in e.get("facts", {}).get("columns", [])).lower()
        score = sum(3 if t in hay_main else (1 if t in cols else 0) for t in terms)
        if score:
            score += {"endorsed": 3, "candidate": 1}.get(e.get("status"), 0)
            score -= 5 if e.get("status") == "deprecated" else 0
            scored.append((score, e))
    scored.sort(key=lambda x: -x[0])
    return [summarize(e) for _, e in scored[:limit]]


def summarize(e: dict) -> dict:
    f = e.get("facts", {})
    return {"id": e["id"], "kind": e["kind"], "ref": e["ref"], "title": e.get("title"),
            "description": e.get("description"), "status": e.get("status"), "tags": e.get("tags", []),
            "lob": e.get("lob", []), "layer": e.get("layer"),
            "proves": [{"state": p.get("state"), "how": p.get("how"), "confidence": p.get("confidence")}
                       for p in e.get("proves", [])],
            "facts": {k: f[k] for k in ("partition_column", "row_count", "last_modified", "status_values",
                                        "time_columns", "key_columns", "daily_volume_avg", "latest_event")
                      if k in f},
            "caveats": e.get("caveats", []), "comments": len(e.get("comments", [])),
            "freshness": freshness(e), "cases": len(e.get("provenance", {}).get("cases", []))}


def _write_index() -> None:
    entries = all_entries()
    idx = [summarize(e) for e in entries]
    ATLAS_DIR.mkdir(parents=True, exist_ok=True)
    (ATLAS_DIR / "index.json").write_text(json.dumps({"generated": _iso(_now()), "count": len(idx),
                                                      "entries": idx}, indent=1) + "\n")
    lines = ["# Source Atlas", "",
             "OWE's catalog of verified data sources. Generated by Source Discovery; edit through the app",
             "(comments, endorse, deprecate) so history stays intact.", "",
             f"{len(idx)} sources · generated {_iso(_now())}", "",
             "| Source | Kind | Status | Proves | Fresh |", "| --- | --- | --- | --- | --- |"]
    for s in sorted(idx, key=lambda s: (s["kind"], s["ref"])):
        proves = ", ".join(p["state"] for p in s["proves"] if p.get("state")) or "—"
        lines.append(f"| `{s['ref']}` | {s['kind']} | {s['status']} | {proves} | "
                     f"{'yes' if s['freshness']['fresh'] else 'stale'} |")
    (ATLAS_DIR / "README.md").write_text("\n".join(lines) + "\n")
    gi = ATLAS_DIR / ".gitignore"
    if not gi.exists():
        gi.write_text(".cache/\n*.tmp\n")


def save_journey(lob: str, journey: str, bindings: dict, case: str) -> Path:
    p = ATLAS_DIR / "journeys" / _slug(lob or "unknown") / f"{_slug(journey or 'journey')}.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    old = json.loads(p.read_text()) if p.exists() else {"lob": lob, "journey": journey, "states": {}, "cases": []}
    old["states"].update(bindings)
    old["cases"] = (old.get("cases", []) + [case])[-30:]
    old["updated"] = _iso(_now())
    p.write_text(json.dumps(old, indent=2) + "\n")
    return p


# -- raw query cache --------------------------------------------------------------------
def cache_get(key: str) -> dict | None:
    p = ATLAS_DIR / ".cache" / "queries" / f"{hashlib.sha256(key.encode()).hexdigest()[:24]}.json"
    if not p.exists():
        return None
    try:
        data = json.loads(p.read_text())
    except json.JSONDecodeError:
        return None
    if _now() - data.get("at", 0) > QUERY_TTL_S:
        return None
    return data


def cache_put(key: str, value: dict) -> None:
    p = ATLAS_DIR / ".cache" / "queries" / f"{hashlib.sha256(key.encode()).hexdigest()[:24]}.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"at": _now(), "key": key[:300], **value}, default=str))


def stats() -> dict:
    entries = all_entries()
    by_status: dict[str, int] = {}
    by_kind: dict[str, int] = {}
    for e in entries:
        by_status[e.get("status", "observed")] = by_status.get(e.get("status", "observed"), 0) + 1
        by_kind[e["kind"]] = by_kind.get(e["kind"], 0) + 1
    return {"dir": str(ATLAS_DIR), "count": len(entries), "by_status": by_status, "by_kind": by_kind}


# -- seed from the curated knowledge pack (owe/context/sources.json) ----------------------
def seed_from_pack(pack_path: Path) -> int:
    """Import the knowledge pack once per pack version, so Discovery starts from what is already verified."""
    try:
        pack = json.loads(Path(pack_path).read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return 0
    marker = ATLAS_DIR / ".seeded"
    version = str(pack.get("version"))
    if marker.exists() and marker.read_text().strip() == version:
        return 0
    n = 0
    for src in pack.get("sources", []):
        table = src.get("table") or ""
        if "." not in table or " " in table:
            continue
        part = (src.get("partition") or "").split(" ")[0] or None
        facts = {"partition_column": part, "row_count": src.get("rows"), "grain": src.get("grain"),
                 "key_columns": src.get("keys"), "status_values": {k: [{"value": v, "n": None} for v in vals]
                                                                  for k, vals in (src.get("status_columns") or {}).items()},
                 "time_columns": list((src.get("time_columns") or {}).keys()), "observations": src.get("observations"),
                 "freshness": src.get("freshness"), "trust": src.get("trust")}
        upsert("table", table, facts={k: v for k, v in facts.items() if v}, by=f"knowledge pack {version}",
               status="candidate", description=src.get("grain") or "", tags=["knowledge-pack", src.get("domain") or "general"],
               proves=[{"state": st, "how": how, "confidence": 0.8} for st, how in (src.get("owe_states") or {}).items()],
               evidence={"what": f"knowledge pack {version}", "source_id": src.get("id")})
        n += 1
    ATLAS_DIR.mkdir(parents=True, exist_ok=True)
    marker.write_text(version)
    return n
