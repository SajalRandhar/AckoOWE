"""SQLite case state, restartable timers and a transactional Supervisor inbox."""
import json
import sqlite3
from uuid import uuid4

from .policy import ASSESSMENT_POLICY, BREACH, RISK

SCHEMA = """
CREATE TABLE IF NOT EXISTS database_mode (id INTEGER PRIMARY KEY CHECK(id=1), mode TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS intake_cursor (
    journey TEXT, version TEXT, cursor TEXT, PRIMARY KEY(journey, version)
);
CREATE TABLE IF NOT EXISTS policies (
    journey TEXT, version TEXT, digest TEXT NOT NULL, PRIMARY KEY(journey, version)
);
CREATE TABLE IF NOT EXISTS runs (
    journey TEXT, case_ref TEXT, version TEXT NOT NULL, started_at TEXT NOT NULL,
    generation INTEGER NOT NULL, checked_at TEXT NOT NULL, next_check_at TEXT,
    case_id TEXT UNIQUE, revision INTEGER NOT NULL, signature TEXT NOT NULL,
    latest TEXT NOT NULL, PRIMARY KEY(journey,case_ref)
);
CREATE INDEX IF NOT EXISTS due ON runs(journey,version,next_check_at);
CREATE TABLE IF NOT EXISTS history (
    journey TEXT, case_ref TEXT, generation INTEGER, result TEXT NOT NULL,
    PRIMARY KEY(journey,case_ref,generation)
);
CREATE VIEW IF NOT EXISTS assessment_history AS
SELECT journey, case_ref, generation,
       json_extract(result, '$.version') AS version,
       json_extract(result, '$.checked_at') AS checked_at,
       json_extract(result, '$.classification') AS classification,
       json_extract(result, '$.classified_at') AS classified_at,
       json_extract(result, '$.node_id') AS node_id,
       json_extract(result, '$.next_check_at') AS next_check_at,
       json_extract(result, '$.next_check.escalation_node_id') AS escalation_node_id
FROM history;
CREATE TABLE IF NOT EXISTS supervisor_ack (
    case_id TEXT, revision INTEGER, PRIMARY KEY(case_id, revision)
);
"""


def connect(path, mode=None):
    db = sqlite3.connect(path, timeout=15, uri=True)
    db.row_factory = sqlite3.Row
    if mode:
        db.executescript(SCHEMA)
        with db:
            db.execute("INSERT OR IGNORE INTO database_mode VALUES(1,?)", (mode,))
            if db.execute("SELECT mode FROM database_mode").fetchone()[0] != mode:
                raise ValueError("use separate databases for fixture and live monitoring")
    return db


def pin(db, policy, digest):
    key = (policy.journey, policy.version)
    with db:
        db.execute("INSERT OR IGNORE INTO policies VALUES(?,?,?)", (*key, digest))
        if db.execute("SELECT digest FROM policies WHERE journey=? AND version=?", key).fetchone()[0] != digest:
            raise ValueError("published policy changed under the same version")


def read_run(db, journey, ref):
    return db.execute("SELECT * FROM runs WHERE journey=? AND case_ref=?", (journey, ref)).fetchone()


def scheduled(db, policy, *, due_at=None):
    """Read only the newest committed history entry for each pinned instance."""
    sql = """SELECT r.case_ref, r.started_at, h.generation,
                    CASE WHEN h.escalation_node_id IS NULL
                           OR json_extract(r.latest, '$.assessment_policy') IS NOT ? THEN h.checked_at
                         ELSE h.next_check_at END AS wake_at
             FROM assessment_history h JOIN runs r USING (journey, case_ref, generation)
             WHERE r.journey=? AND r.version=? AND h.next_check_at IS NOT NULL"""
    params = [ASSESSMENT_POLICY, policy.journey, policy.version]
    if due_at is not None:
        sql += " AND wake_at<=?"
        params.append(due_at)
    sql += " ORDER BY wake_at,r.case_ref"
    if due_at is None:
        return db.execute(sql + " LIMIT 1", params).fetchone()
    return db.execute(sql, params).fetchall()


class ConcurrentAssessment(ValueError):
    """Another worker committed this generation first."""


def save(db, result, prior):
    journey, ref = result["journey_name"], result["case_ref"]
    active = result["classification"] in (BREACH, RISK)
    signature = json.dumps([result["node_id"], result["classification"], result["state"],
                            [(r["rule_id"], r["label"], r["due_at"])
                             for r in result["deadlines"] if r["label"] in (BREACH, RISK)]])
    with db:
        db.execute("BEGIN IMMEDIATE")
        current = read_run(db, journey, ref)
        generation = prior["generation"] if prior else 0
        if (current["generation"] if current else 0) != generation:
            raise ConcurrentAssessment("concurrent assessment committed first; retry")
        case_id = prior["case_id"] if prior else None
        if active and not case_id:
            case_id = "case_" + uuid4().hex
        revision = prior["revision"] if prior else 0
        prior_result = json.loads(prior["latest"]) if prior else {}
        previous_deadlines = prior_result.get("deadlines") or [{}]
        previous_progress = previous_deadlines[0].get("forecast", {}).get("from_node")
        if active and (not prior or signature != prior["signature"] or previous_progress != result.get("progress_node_id") or
                       prior_result.get("assessment_policy") != ASSESSMENT_POLICY):
            revision += 1
        result.update(case_id=case_id, revision=revision,
                      mode=db.execute("SELECT mode FROM database_mode").fetchone()[0])
        payload = json.dumps(result, sort_keys=True)
        db.execute("""INSERT INTO runs VALUES(?,?,?,?,?,?,?,?,?,?,?)
                      ON CONFLICT(journey,case_ref) DO UPDATE SET generation=excluded.generation,
                      checked_at=excluded.checked_at, next_check_at=excluded.next_check_at,
                      case_id=excluded.case_id,revision=excluded.revision,
                      signature=excluded.signature, latest=excluded.latest""",
                   (journey, ref, result["version"], result["started_at"], generation+1,
                    result["checked_at"], result["next_check_at"], case_id, revision, signature, payload))
        db.execute("INSERT INTO history VALUES(?,?,?,?)", (journey, ref, generation+1, payload))
    return result


def inbox(db):
    rows = db.execute("""SELECT latest FROM runs r WHERE case_id IS NOT NULL
                         AND json_extract(r.latest, '$.assessment_policy') = ?
                         AND NOT EXISTS (SELECT 1 FROM supervisor_ack a
                         WHERE a.case_id=r.case_id AND a.revision=r.revision)
                         ORDER BY next_check_at, case_id""", (ASSESSMENT_POLICY,))
    for row in rows:
        result = json.loads(row[0])
        if result["classification"] in (BREACH, RISK) and result.get("node_id"):
            result.setdefault("escalation_node_id", result["node_id"])
            result.setdefault("progress_node_id", result["deadlines"][0]["forecast"]["from_node"])
            yield result


def status(db, journey, version):
    """Summarize current case state and the newest example of each SLA classification."""
    rows = db.execute("""WITH cases AS (
        SELECT r.*,
               CASE WHEN json_extract(r.latest, '$.state')='forecast_unavailable' THEN 'Forecast unavailable'
                    ELSE json_extract(r.latest, '$.classification') END AS classification,
               (json_extract(r.latest, '$.classification') IN (?, ?)
                AND r.case_id IS NOT NULL AND json_extract(r.latest, '$.node_id') IS NOT NULL
                AND a.case_id IS NULL) AS pending
        FROM runs r LEFT JOIN supervisor_ack a USING (case_id, revision)
        WHERE r.journey=? AND r.version=? AND json_extract(r.latest, '$.assessment_policy')=?
    ), ranked AS (
        SELECT *,
               COUNT(*) OVER (PARTITION BY classification) AS count,
               SUM(generation) OVER (PARTITION BY classification) AS checks,
               SUM(pending) OVER (PARTITION BY classification) AS handoffs,
               ROW_NUMBER() OVER (PARTITION BY classification ORDER BY checked_at DESC, case_ref) AS rank
        FROM cases
    )
    SELECT classification, count, checks, handoffs, latest, generation, pending
    FROM ranked WHERE rank=1""", (BREACH, RISK, journey, version, ASSESSMENT_POLICY))
    result = dict(counts={}, checks=0, handoffs=0, examples=[])
    for row in rows:
        result['checks'] += row['checks']
        result['handoffs'] += row['handoffs'] or 0
        classification = row['classification']
        if classification is None:
            continue
        result['counts'][classification] = row['count']
        latest = json.loads(row['latest'])
        checkpoint = next(iter(latest['deadlines']), {})
        result['examples'].append(dict(
            classification=classification, case_id=latest['case_id'], case_ref=latest['case_ref'],
            node_id=latest['node_id'], checkpoint_node_id=checkpoint.get('to_node'), due_at=checkpoint.get('due_at'),
            projected_at=checkpoint.get('forecast', {}).get('projected_at'),
            checked_at=latest['checked_at'], next_check=latest['next_check'],
            generation=row['generation'], pending_handoff=bool(row['pending']),
            revision=latest['revision']))
    return result


def acknowledge(db, case_id, revision):
    with db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT latest FROM runs WHERE case_id=? AND revision=?",
                         (case_id, revision)).fetchone()
        latest = json.loads(row[0]) if row else {}
        if latest.get("assessment_policy") != ASSESSMENT_POLICY or latest.get("classification") not in (BREACH, RISK):
            raise ValueError("handoff superseded or unknown")
        db.execute("INSERT OR IGNORE INTO supervisor_ack VALUES(?,?)", (case_id, revision))
