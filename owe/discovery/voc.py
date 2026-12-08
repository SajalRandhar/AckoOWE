"""Voice of Customer insights for Ask OWE.

Reads support-ticket aggregates from BigQuery (no ticket text, no customer fields), groups them into
customer problems (LoB · journey · ticket type · reason) and returns the top 10% of problems by volume,
each with a ready-to-use problem statement for a new case.

Source: ``cs_gold.datamart_tickets_summary_wisdom_poc_v2`` (masked ticket summary; ~200 MB per refresh,
dry-run first and capped). Without working BigQuery access (service account or gcloud login) the module serves a labelled snapshot captured
on 7 Dec 2026 from the same query (``owe/context/voc_snapshot.json``).
"""
from __future__ import annotations

import json
import math
import threading
import time
from pathlib import Path

import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone

from .config import DATA_DIR, settings

TABLE = "cs_gold.datamart_tickets_summary_wisdom_poc_v2"
SNAPSHOT = Path(__file__).resolve().parent.parent / "context" / "voc_snapshot.json"
CACHE_TTL = 30 * 60
MAX_BYTES = 1024 ** 3

WINDOWS = (7, 14)
DEFAULT_DAYS = 14

SQL = """WITH t AS (
  SELECT lob, journey, fd_type, fd_sub_type1, fd_sub_type2, is_escalated, reopened_at, created_at, resolved_at,
         created_at >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL {days} DAY) AS cur
  FROM `{project}.{table}`
  WHERE created_at >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL {days2} DAY)
    AND lob IS NOT NULL AND journey IS NOT NULL AND fd_type IS NOT NULL AND fd_sub_type1 IS NOT NULL
), g AS (
  SELECT lob, journey, fd_type, fd_sub_type1,
         COUNTIF(cur) AS tickets, COUNTIF(NOT cur) AS prev_tickets,
         COUNTIF(cur AND is_escalated) AS escalated, COUNTIF(cur AND reopened_at IS NOT NULL) AS reopened,
         APPROX_QUANTILES(IF(cur AND resolved_at IS NOT NULL, TIMESTAMP_DIFF(resolved_at, created_at, MINUTE), NULL), 2)[OFFSET(1)] AS p50_resolve_min,
         APPROX_TOP_COUNT(IF(cur, fd_sub_type2, NULL), 4) AS top_raw,
         CAST(MAX(IF(cur, created_at, NULL)) AS STRING) AS last_seen
  FROM t GROUP BY 1, 2, 3, 4 HAVING tickets > 0)
SELECT lob, journey, fd_type, fd_sub_type1, tickets, prev_tickets, escalated, reopened, p50_resolve_min,
       ARRAY(SELECT AS STRUCT value, count FROM UNNEST(top_raw) WHERE value IS NOT NULL) AS outcomes, last_seen
FROM g ORDER BY tickets DESC LIMIT 600"""

DAILY_SQL = """SELECT lob, CAST(DATE(created_at, 'Asia/Kolkata') AS STRING) AS d, COUNT(*) AS n
FROM `{project}.{table}`
WHERE created_at >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL {days2} DAY)
  AND lob IS NOT NULL AND journey IS NOT NULL AND fd_type IS NOT NULL AND fd_sub_type1 IS NOT NULL
GROUP BY 1, 2 ORDER BY 2, 1"""

# Contact reasons that describe the call, not a customer problem a journey can fix.
NOISE = ("undefined", "incorrect ivr", "no response from customer", "network fluct", "call drop", "blank call",
         "wrong number", "test", "spam", "non- acko", "non - acko", "non-acko", "other company", "promotional", "non grievance", "probable escalation", "na")

LOB_GROUP = [
    ("Health", ("health", "hcrm", "gmc")), ("Auto", ("auto",)), ("Electronics", ("electronic",)),
    ("Embedded", ("embedded",)), ("Travel", ("travel", "airpass")), ("Roadside", ("rsa",)),
    ("ACKO Drive", ("drive",)), ("Life", ("life",)),
]

_lock = threading.Lock()
_cache: dict = {}


def lob_group(lob: str) -> str:
    low = (lob or "").lower()
    return next((g for g, keys in LOB_GROUP if any(k in low for k in keys)), "Other")


def _noise(r: dict) -> bool:
    parts = [str(r.get(k) or "").strip().lower() for k in ("lob", "journey", "fd_type", "fd_sub_type1")]
    return any(p in ("", "na", "none", "null") for p in parts) or any(
        n in p for p in parts[1:] for n in NOISE if n != "na") or any(n in parts[0] for n in ("probable escalation", "non grievance"))


def _dur(m):
    if m is None:
        return None
    m = float(m)
    return f"{round(m)} min" if m < 90 else f"{m / 60:.1f} h" if m < 2880 else f"{m / 1440:.1f} days"


def _statement(p: dict, days: int) -> str:
    """An elaborate journey-construction goal the Brief agent can work from directly."""
    j = p["journey"] if p["journey"].lower().startswith(p["lob_group"].lower()) else f"{p['lob_group']} {p['journey']}"
    trend = "flat" if not p["change_pct"] else f"{'up' if p['change_pct'] > 0 else 'down'} {abs(p['change_pct'])}%"
    outs = ", ".join(f"{o['label']} ({o['n']:,})" for o in p["outcomes"]) or "not recorded"
    lines = [
        f"Problem: {p['lob_group']} customers in the {j} journey keep contacting support about "
        f"“{p['type']}: {p['reason']}”.",
        f"Evidence (support tickets, last {days} days): {p['tickets']:,} tickets, {trend} vs the previous {days} days; "
        f"#{p['rank']} of all customer problems ({p['share_pct']}% of classified tickets); "
        f"{p['reopen_pct']}% reopened; median time to resolve {p['resolve_p50'] or 'unknown'}. "
        f"How support closed them: {outs}. Source LoB: {p['lob']}.",
        f"Journey to construct: map the {j} journey end to end, from the customer action that "
        f"starts it to the promised outcome, with every step where a customer could need “{p['reason'].lower()}”.",
        "For each step, find: the production event or table that proves the customer reached it, the timestamp that "
        "starts its clock, the normal time to the next step (p50/p95), the owning team, and what the customer sees.",
        "Pinpoint where these customers stall or lack information, whether the cause is a system gap, a missing "
        "self-serve path or a communication gap, and which nodes could be recovered automatically versus by a person.",
        f"Goal: fewer “{p['type']}” contacts in {j}, each stuck customer detected before "
        "they call, and every recovery proven by fresh source evidence.",
    ]
    return "\n".join(lines)


def _merge_unique(rows: list[dict]) -> list[dict]:
    """One cluster per customer problem: rows that differ only by source LoB spelling are one problem."""
    merged: dict[tuple, dict] = {}
    for r in sorted(rows, key=lambda r: -int(r["tickets"])):
        key = tuple(" ".join(str(r[k]).lower().split()) for k in ("journey", "fd_type", "fd_sub_type1")) + (lob_group(r["lob"]),)
        m = merged.get(key)
        if m is None:
            merged[key] = {**r, "outcomes": list(r.get("outcomes") or [])}
            continue
        for k in ("tickets", "prev_tickets", "escalated", "reopened"):
            m[k] = int(m.get(k) or 0) + int(r.get(k) or 0)
        seen = {(o[0] if isinstance(o, list) else o.get("value")): o for o in m["outcomes"]}
        for o in r.get("outcomes") or []:
            label, n = (o[0], o[1]) if isinstance(o, list) else (o.get("value"), o.get("count") or 0)
            if label in seen:
                cur = seen[label]
                if isinstance(cur, list): cur[1] = int(cur[1]) + int(n)
                else: cur["count"] = int(cur.get("count") or 0) + int(n)
            else:
                m["outcomes"].append(o); seen[label] = o
        m["last_seen"] = max(str(m.get("last_seen") or ""), str(r.get("last_seen") or "")) or None
    return list(merged.values())


def build(rows: list[dict], meta: dict, days: int = DEFAULT_DAYS, daily: list | None = None) -> dict:
    clean = _merge_unique([r for r in rows if not _noise(r) and int(r.get("tickets") or 0) > 0])
    clean.sort(key=lambda r: -int(r["tickets"]))
    total = sum(int(r["tickets"]) for r in clean) or 1
    k = max(1, math.ceil(len(clean) * 0.10))
    problems = []
    for i, r in enumerate(clean[:k]):
        n, prev = int(r["tickets"]), int(r.get("prev_tickets") or 0)
        outcomes = [{"label": o[0], "n": int(o[1])} if isinstance(o, list) else {"label": o.get("value"), "n": int(o.get("count") or 0)}
                    for o in (r.get("outcomes") or [])]
        p = dict(id=f"voc-{i + 1}", rank=i + 1, lob=r["lob"], lob_group=lob_group(r["lob"]), journey=r["journey"],
                 type=r["fd_type"], reason=r["fd_sub_type1"], tickets=n, prev_tickets=prev,
                 change_pct=None if not prev else round((n - prev) * 100 / prev),
                 share_pct=round(n * 100 / total, 1), reopen_pct=round(int(r.get("reopened") or 0) * 100 / n, 1),
                 escalated=int(r.get("escalated") or 0), resolve_p50=_dur(r.get("p50_resolve_min")),
                 outcomes=[o for o in outcomes if o["label"]][:3], last_seen=r.get("last_seen"))
        p["title"] = f"{p['type']}: {p['reason']}"
        p["statement"] = _statement(p, days)
        problems.append(p)
    lobs: dict[str, dict] = {}
    for r in clean:
        g = lobs.setdefault(lob_group(r["lob"]), {"lob": lob_group(r["lob"]), "tickets": 0, "prev": 0, "problems": 0, "top": 0})
        g["tickets"] += int(r["tickets"]); g["prev"] += int(r.get("prev_tickets") or 0); g["problems"] += 1
    for p in problems:
        lobs[p["lob_group"]]["top"] += 1
    for g in lobs.values():
        g["change_pct"] = None if not g["prev"] else round((g["tickets"] - g["prev"]) * 100 / g["prev"])
    top_total = sum(p["tickets"] for p in problems)
    series: dict[str, dict] = {}
    for r in daily or []:
        g = lob_group(r["lob"])
        if g == "Other":
            continue
        series.setdefault(g, {})
        series[g][r["d"]] = series[g].get(r["d"], 0) + int(r["n"])
    dates = sorted({d for v in series.values() for d in v})
    trend = dict(dates=dates, lobs={g: [v.get(d, 0) for d in dates] for g, v in series.items()})
    return dict(meta={**meta, "days": days}, problems=problems, trend=trend, lobs=sorted(lobs.values(), key=lambda g: -g["tickets"]),
                totals=dict(tickets=total, problems=len(clean), top=len(problems), top_tickets=top_total,
                            top_share_pct=round(top_total * 100 / total, 1)))


def _snapshot(days: int) -> dict:
    data = json.loads(SNAPSHOT.read_text())
    w = data["windows"][str(days)]
    meta = {**data["meta"], "mode": "snapshot", "window": f"last {days} days vs the {days} days before",
            "bytes_processed": w.get("bytes_processed")}
    return build(w["rows"], meta, days, data.get("daily"))


def _live(days: int) -> dict:
    from .connectors.bigquery import Warehouse
    wh = Warehouse()
    fmt = dict(project=settings.bq_project, table=TABLE, days=days, days2=days * 2)
    t0 = time.time()
    res = wh._run("voc_insights", SQL.format(**fmt), {}, scans_data=True, cap=MAX_BYTES)
    daily = wh._run("voc_daily", DAILY_SQL.format(**{**fmt, "days2": 28}), {}, scans_data=True, cap=MAX_BYTES)
    return build(res.rows, dict(source=f"{settings.bq_project}.{TABLE}",
                                captured_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                                window=f"last {days} days vs the {days} days before", mode="live",
                                bytes_processed=res.bytes_processed + daily.bytes_processed,
                                seconds=round(time.time() - t0, 1), sql=res.sql,
                                note="Aggregate counts only (no ticket text, no customer fields)."), days, daily.rows)


IST = timezone(timedelta(hours=5, minutes=30))


def _db():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(DATA_DIR / "voc.sqlite3", timeout=10)
    db.execute("""CREATE TABLE IF NOT EXISTS voc_daily (
        day TEXT NOT NULL, days INTEGER NOT NULL, mode TEXT NOT NULL, captured_at TEXT NOT NULL,
        payload TEXT NOT NULL, PRIMARY KEY (day, days))""")
    return db


def _day_of(iso: str | None) -> str:
    try:
        return datetime.fromisoformat((iso or "").replace("Z", "+00:00")).astimezone(IST).date().isoformat()
    except ValueError:
        return datetime.now(IST).date().isoformat()


def _persist(out: dict, days: int) -> None:
    """One insight board per IST day and window. A live capture replaces a snapshot for that day."""
    day = _day_of(out["meta"].get("captured_at"))
    out["meta"]["day"] = day
    with closing(_db()) as db, db:
        row = db.execute("SELECT mode FROM voc_daily WHERE day=? AND days=?", (day, days)).fetchone()
        if row and row[0] == "live" and out["meta"].get("mode") != "live":
            return
        db.execute("INSERT OR REPLACE INTO voc_daily VALUES (?,?,?,?,?)",
                   (day, days, out["meta"].get("mode", ""), out["meta"].get("captured_at", ""), json.dumps(out)))


def _stored(day: str, days: int) -> dict | None:
    with closing(_db()) as db:
        row = db.execute("SELECT payload FROM voc_daily WHERE day=? AND days=?", (day, days)).fetchone()
    return json.loads(row[0]) if row else None


def history(days: int = DEFAULT_DAYS) -> list[dict]:
    with closing(_db()) as db:
        rows = db.execute("SELECT day, mode, captured_at, payload FROM voc_daily WHERE days=? ORDER BY day DESC LIMIT 90",
                          (days,)).fetchall()
    out = []
    for day, mode, at, payload in rows:
        t = json.loads(payload).get("totals", {})
        out.append(dict(day=day, mode=mode, captured_at=at, tickets=t.get("tickets"), top=t.get("top")))
    return out


def _compare(cur: dict, days: int) -> dict:
    """Rank movement against the previous stored board."""
    day = cur["meta"].get("day")
    prev_day = next((h["day"] for h in history(days) if h["day"] < (day or "9999")), None)
    prev = _stored(prev_day, days) if prev_day else None
    ranks = {(p["lob"], p["journey"], p["type"], p["reason"]): p["rank"] for p in (prev or {}).get("problems", [])}
    for p in cur["problems"]:
        r = ranks.get((p["lob"], p["journey"], p["type"], p["reason"]))
        p["prev_rank"] = r
        p["movement"] = None if not prev else ("new" if r is None else r - p["rank"])
    cur["compare"] = dict(prev_day=prev_day, new=sum(1 for p in cur["problems"] if p["movement"] == "new")) if prev else None
    return cur


def insights(refresh: bool = False, days: int = DEFAULT_DAYS, day: str | None = None) -> dict:
    """Top 10% VoC problems. Live when BigQuery works, else the labelled snapshot.

    Every board is stored per day in ``.owe/discovery/voc.sqlite3`` so the Ask page can show a calendar
    of past boards and how problems moved. Pass ``day`` to read a stored board.
    """
    days = days if days in WINDOWS else DEFAULT_DAYS
    if day:
        stored = _stored(day, days)
        if not stored:
            raise KeyError(f"No insight board stored for {day}")
        return {**_compare(stored, days), "history": history(days), "stored": True}
    out = _insights(refresh, days)
    return {**_compare(out, days), "history": history(days)}


def _insights(refresh: bool, days: int) -> dict:
    """Top 10% VoC problems. Live when BigQuery works, else the labelled snapshot."""
    with _lock:
        hit = _cache.get(days)
        if hit and not refresh and time.time() - hit[0] < CACHE_TTL:
            return {**hit[1], "cached": True}
        out = None
        if not settings.demo:
            try:
                out = _live(days)
            except Exception as exc:  # fall back, but say why
                out = _snapshot(days)
                out["meta"]["fallback_reason"] = f"Live query failed: {type(exc).__name__}: {str(exc)[:200]}"
        if out is None:
            out = _snapshot(days)
            out["meta"]["fallback_reason"] = "BigQuery is not connected on this machine (run gcloud auth login on VPN)."
        _persist(out, days)
        _cache[days] = (time.time(), out)
        return out
