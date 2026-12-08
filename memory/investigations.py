import json
import sqlite3
from contextlib import closing
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from core.contracts import IssueScope


class InvestigationStore:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self.connect()) as db, db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS investigations (id TEXT PRIMARY KEY, record TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS discovery_reviews (id TEXT PRIMARY KEY, verdict TEXT NOT NULL, note TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS trace_runs (
                    id TEXT PRIMARY KEY, owner_id TEXT NOT NULL, created_at TEXT NOT NULL, scope TEXT NOT NULL,
                    status TEXT NOT NULL, result TEXT
                );
                CREATE TABLE IF NOT EXISTS trace_revisions (
                    id TEXT PRIMARY KEY REFERENCES trace_runs(id), parent_id TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS trace_owner_runs ON trace_runs(owner_id, created_at);
                CREATE TABLE IF NOT EXISTS trace_activity (
                    sequence INTEGER PRIMARY KEY, run_id TEXT NOT NULL REFERENCES trace_runs(id), step TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS trace_run_activity ON trace_activity(run_id, sequence);
            """)

    def connect(self):
        return sqlite3.connect(self.path)

    def queue(self, scope: IssueScope, owner_id: str, parent_id: str | None = None) -> dict | None:
        run = {'id': uuid4().hex[:24], 'created_at': datetime.now(timezone.utc).isoformat(),
               'owner_id': owner_id, 'scope': asdict(scope), 'status': 'queued'}
        with closing(self.connect()) as db, db:
            cursor = db.execute("""
                INSERT INTO trace_runs
                SELECT ?, ?, ?, ?, 'queued', NULL
                WHERE (SELECT count(*) FROM trace_runs WHERE owner_id=? AND status IN ('queued', 'running')) < 32
            """, (run['id'], owner_id, run['created_at'], json.dumps(run['scope']), owner_id))
            if not cursor.rowcount:
                return None
            if parent_id:
                db.execute('INSERT INTO trace_revisions VALUES (?, ?)', (run['id'], parent_id))
                run['parent_id'] = parent_id
        return run

    def recover(self) -> list[str]:
        # The demo server owns a single worker pool. Interrupted read-only jobs can restart from the brief.
        with closing(self.connect()) as db, db:
            db.execute("""
                INSERT INTO trace_activity (run_id, step)
                SELECT id, ? FROM trace_runs WHERE status='running'
            """, (json.dumps({'label': 'Server restarted. Restarting the read-only discovery.', 'status': 'complete'}),))
            db.execute("UPDATE trace_runs SET status='queued' WHERE status='running'")
            return [row[0] for row in db.execute("SELECT id FROM trace_runs WHERE status='queued' ORDER BY created_at")]

    def claim(self, run_id: str) -> IssueScope | None:
        with closing(self.connect()) as db, db:
            row = db.execute("UPDATE trace_runs SET status='running' WHERE id=? AND status='queued' RETURNING scope",
                             (run_id,)).fetchone()
        return IssueScope(**json.loads(row[0])) if row else None

    def append(self, run_id: str, step: dict):
        with closing(self.connect()) as db, db:
            db.execute('INSERT INTO trace_activity (run_id, step) VALUES (?, ?)', (run_id, json.dumps(step)))

    def finish(self, run_id: str, result: dict):
        with closing(self.connect()) as db, db:
            db.execute("UPDATE trace_runs SET status='succeeded', result=? WHERE id=? AND status='running'",
                       (json.dumps(result), run_id))
            db.execute('INSERT INTO trace_activity (run_id, step) VALUES (?, ?)',
                       (run_id, json.dumps({'label': 'Saved the discovery and source references', 'status': 'complete'})))

    def fail(self, run_id: str):
        with closing(self.connect()) as db, db:
            db.execute("UPDATE trace_runs SET status='failed' WHERE id=? AND status='running'", (run_id,))

    def recent(self, owner_id: str, before: tuple[str, str] | None = None) -> list[dict]:
        with closing(self.connect()) as db:
            return [{'id': run_id, 'status': status, 'scope': json.loads(scope), 'parent_id': parent}
                    for run_id, status, scope, parent, _ in db.execute("""
                        WITH personal_history(id, status, scope, parent, created_at) AS (
                            SELECT t.id, t.status, t.scope, r.parent_id, t.created_at FROM trace_runs t
                            LEFT JOIN trace_revisions r USING (id) WHERE t.owner_id=?
                            UNION ALL
                            SELECT id, 'succeeded', json_extract(record, '$.scope'), NULL,
                                   json_extract(record, '$.created_at')
                            FROM investigations WHERE json_extract(record, '$.owner_id')=?
                        )
                        SELECT * FROM personal_history
                        WHERE (? IS NULL OR (created_at, id) < (?, ?))
                        ORDER BY created_at DESC, id DESC LIMIT 21
                    """, (owner_id, owner_id, before[0] if before else None, *(before or (None, None))))]

    def get(self, run_id: str) -> dict | None:
        with closing(self.connect()) as db:
            db.execute('BEGIN')
            row = db.execute(
                'SELECT owner_id, created_at, scope, status, result, parent_id FROM trace_runs LEFT JOIN trace_revisions USING (id) WHERE id=?', (run_id,)).fetchone()
            review = db.execute('SELECT verdict, note FROM discovery_reviews WHERE id=?', (run_id,)).fetchone()
            if row:
                owner_id, created_at, scope, status, result, parent_id = row
                activity = [json.loads(step) for (step,) in db.execute(
                    'SELECT step FROM trace_activity WHERE run_id=? ORDER BY sequence', (run_id,))]
                record = {'id': run_id, 'owner_id': owner_id, 'created_at': created_at, 'scope': json.loads(scope),
                          'status': status, 'activity': activity, 'result': json.loads(result) if result else None, 'parent_id': parent_id}
                if record['result']:
                    record['result']['activity'] = activity
            else:
                legacy = db.execute('SELECT record FROM investigations WHERE id=?', (run_id,)).fetchone()
                if not legacy:
                    return None
                record = {'status': 'succeeded', **json.loads(legacy[0])}
        if review:
            record['review'] = {'verdict': review[0], 'note': review[1]}
        return record

    def review(self, run_id: str, verdict: str, note: str):
        with closing(self.connect()) as db, db:
            db.execute('INSERT INTO discovery_reviews VALUES (?, ?, ?) ON CONFLICT(id) DO UPDATE SET verdict=excluded.verdict, note=excluded.note',
                       (run_id, verdict, note))
        return self.get(run_id)
