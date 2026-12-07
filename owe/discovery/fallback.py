"""Rule-based discovery: the same tools, the same trace, no LLM.

Used when Bifrost is unreachable so the platform still works on any laptop. Each step states
its reason exactly as the agent would; the UI labels the run "rule-based".
"""
from __future__ import annotations

import json
import re

from .guards import dataset_layer


def _say(runner, text):
    runner.case.emit("narration", text=text, mode="rules")


def run_rules(runner):
    case = runner.case
    p = case.data["problem"]
    st = p.get("search_terms", {})
    states = [s["state"] for s in p.get("journey_states", [])]
    terms = list(dict.fromkeys(st.get("tables", []) + st.get("events", [])))[:5]

    runner.call_tool("set_plan", {"why": "Lay out the rule-based plan.", "steps": [
        "Check the Source Atlas for known sources",
        "Search the code that writes these states (GitHub first) and mine its warehouse tables",
        "Resolve the code-linked warehouse tables and their status columns",
        "Describe and profile the best candidates",
        "Find frontend events and their volume",
        "Map sources to journey states; record gaps"]})

    runner.call_tool("update_plan", {"why": "Starting.", "index": 0, "status": "in_progress"})
    atlas_res, _ = runner.call_tool("atlas_search", {"why": "Earlier cases may already have verified sources.",
                                                     "terms": terms + states})
    runner.call_tool("update_plan", {"why": "Atlas checked.", "index": 0, "status": "done",
                                     "note": f"{len(atlas_res.get('hits', []))} known"})

    runner.call_tool("update_plan", {"why": "Next.", "index": 1, "status": "in_progress"})
    code_ok = False
    code_tables: list[str] = []
    if st.get("code"):
        res, code_ok = runner.call_tool("code_search", {
            "why": "GitHub first: find where the state is written and which warehouse tables the code links, "
                   "before any warehouse catalog is touched.",
            "query": st["code"][0]})
        if code_ok:
            blob = json.dumps(res.get("hits", []))
            code_tables = list(dict.fromkeys(re.findall(r"[a-z][a-z0-9_]+\.[a-z][a-z0-9_]+\.[a-z][a-z0-9_]+", blob)))[:3]
            if code_tables:
                _say(runner, f"Code links these warehouse tables: {', '.join(code_tables)}. "
                             "Only these will be resolved in the warehouse (cost control).")
    runner.call_tool("update_plan", {"why": "Code step.", "index": 1, "status": "done" if code_ok else "skipped",
                                     "note": f"{len(code_tables)} code-linked table(s)" if code_ok
                                     else "no code source configured"})

    runner.call_tool("update_plan", {"why": "Next.", "index": 2, "status": "in_progress"})
    candidates = []
    table_terms = code_tables or st.get("tables", [])[:3]
    for t in table_terms:
        _say(runner, f"Looking for tables named like '{t}'.")
        res, ok = runner.call_tool("warehouse_find_tables", {
            "why": f"'{t}' is linked by code" if code_tables else f"'{t}' is a key term in the problem.",
            "pattern": t})
        if ok:
            candidates += [r for r in res.get("tables", []) if r["layer"] in {"silver", "gold"}][:3]
    if not code_tables:
        for c in st.get("columns", [])[:2]:
            runner.call_tool("warehouse_find_columns", {"why": f"Status columns like '{c}' usually encode journey state.",
                                                        "pattern": c})
    runner.call_tool("update_plan", {"why": "Searched.", "index": 2, "status": "done",
                                     "note": f"{len(candidates)} silver/gold candidates"})

    runner.call_tool("update_plan", {"why": "Next.", "index": 3, "status": "in_progress"})
    seen, described = set(), []
    for c in candidates:
        ref = f"{c['dataset']}.{c['table']}"
        if ref in seen or len(described) >= 3:
            continue
        seen.add(ref)
        res, ok = runner.call_tool("warehouse_describe_table", {"why": f"{ref} is a top-ranked {c['layer']} candidate.",
                                                                "table": ref})
        if ok:
            described.append((ref, res))
            status_cols = [s for s in res.get("status_columns", []) if re.search(r"status|state|stage", s)]
            if status_cols:
                runner.call_tool("warehouse_profile_column", {"why": f"Learn the real values of {status_cols[0]}.",
                                                              "table": ref, "column": status_cols[0], "days": 7})
    runner.call_tool("update_plan", {"why": "Described.", "index": 3, "status": "done"})

    runner.call_tool("update_plan", {"why": "Next.", "index": 4, "status": "in_progress"})
    ev_pat = "|".join(st.get("events", [])[:4]) or "checkout"
    evs, ok = runner.call_tool("events_search", {"why": "Frontend events show what customers saw and tapped.",
                                                 "pattern": ev_pat})
    top_events = (evs.get("warehouse") or [])[:2] if ok else []
    for e in top_events:
        runner.call_tool("event_volume", {"why": f"Is {e['event']} still firing at normal volume?", "event": e["ref"]})
    runner.call_tool("update_plan", {"why": "Events done.", "index": 4, "status": "done"})

    runner.call_tool("update_plan", {"why": "Next.", "index": 5, "status": "in_progress"})
    covered = set()
    for st_name in states:
        stem = st_name.split(".")[0]
        tab = next(((r, res) for r, res in described if stem in r), None)
        if tab:
            ref, res = tab
            runner.call_tool("record_source", {
                "why": f"{ref} matches '{stem}' and has status/time columns.", "state": st_name, "kind": "table",
                "ref": ref, "how": f"status column(s) {', '.join(res.get('status_columns', [])[:2])} — exact value to confirm",
                "key": (res.get("key_columns") or [None])[0], "confidence": 0.5,
                "evidence_steps": [], "description": f"{dataset_layer(ref.split('.')[0])} table for {stem}",
                "tags": [stem, p.get("lob") or "unknown"], "caveats": ["rule-based match; value mapping unconfirmed"]})
            covered.add(st_name)
            continue
        ev = next((e for e in top_events if stem in e["event"]), None)
        if ev:
            runner.call_tool("record_source", {"why": f"Event {ev['event']} matches '{stem}'.", "state": st_name,
                                               "kind": "event", "ref": ev["ref"], "how": "event fired",
                                               "key": "user_id / anonymous_id", "confidence": 0.4, "evidence_steps": [],
                                               "tags": [stem]})
            covered.add(st_name)
    for st_name in states:
        if st_name not in covered:
            runner.call_tool("record_gap", {"why": "No code-linked source matched this state.", "state": st_name,
                                            "missing": "no code-linked table or event matched by name",
                                            "tried": "code search first, then name search on code-linked terms",
                                            "suggestion": "connect the AI gateway for deeper search, or name the owning service"})
    runner.call_tool("update_plan", {"why": "Mapped.", "index": 5, "status": "done"})
    runner.call_tool("finish", {"why": "Rule-based pass complete.",
                                "summary": f"Rule-based pass: {len(covered)} of {len(states)} states have a candidate source. "
                                           "Connect the AI gateway for a deeper, reasoned investigation."})
    case.data["summary"] = f"Rule-based pass: {len(covered)} of {len(states)} states have a candidate source."
