import json
import sqlite3
from uuid import uuid4
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path


class PulseSnapshotStore:
    def __init__(self, database: Path):
        self.database = database
        with closing(sqlite3.connect(database)) as db, db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS pulse_snapshots (scope TEXT PRIMARY KEY, payload TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS pulse_updates (
                    id TEXT PRIMARY KEY, scope TEXT NOT NULL, employee TEXT NOT NULL, status TEXT NOT NULL,
                    model TEXT NOT NULL, version TEXT NOT NULL, error TEXT, result TEXT
                );
                CREATE UNIQUE INDEX IF NOT EXISTS pulse_one_update_per_scope ON pulse_updates(scope)
                    WHERE status IN ('queued', 'running');
            ''')
            db.execute("UPDATE pulse_updates SET status='failed', error='Server restarted. The previous snapshot is still saved.' "
                       "WHERE status IN ('queued', 'running')")

    def get(self, scope: str) -> dict | None:
        with closing(sqlite3.connect(self.database)) as db:
            row = db.execute('SELECT payload FROM pulse_snapshots WHERE scope = ?', (scope,)).fetchone()
            return json.loads(row[0]) if row else None

    def publish(self, scope: str, data: dict, *, replace: bool = False) -> dict:
        snapshot = {**data, 'refreshed_at': datetime.now(timezone.utc).isoformat()}
        with closing(sqlite3.connect(self.database)) as db, db:
            if replace:
                query = 'INSERT INTO pulse_snapshots VALUES (?, ?) ON CONFLICT(scope) DO UPDATE SET payload = excluded.payload'
            else:
                query = 'INSERT OR IGNORE INTO pulse_snapshots VALUES (?, ?)'
            db.execute(query, (scope, json.dumps(snapshot)))
            row = db.execute('SELECT payload FROM pulse_snapshots WHERE scope = ?', (scope,)).fetchone()
            return json.loads(row[0])

    def queue(self, scope: str, employee: str, model: str, version: str) -> str | None:
        job_id = uuid4().hex
        with closing(sqlite3.connect(self.database)) as db, db:
            cursor = db.execute("INSERT OR IGNORE INTO pulse_updates VALUES (?, ?, ?, 'queued', ?, ?, NULL, NULL)",
                                (job_id, scope, employee, model, version))
            return job_id if cursor.rowcount else None

    def start(self, job_id: str) -> bool:
        with closing(sqlite3.connect(self.database)) as db, db:
            cursor = db.execute("UPDATE pulse_updates SET status='running' WHERE id=? AND status='queued'", (job_id,))
            return bool(cursor.rowcount)

    def finish(self, job_id: str, data: dict):
        payload = json.dumps({**data, 'refreshed_at': datetime.now(timezone.utc).isoformat()})
        with closing(sqlite3.connect(self.database)) as db, db:
            row = db.execute("UPDATE pulse_updates SET status='succeeded', result=? WHERE id=? AND status='running' RETURNING scope",
                             (payload, job_id)).fetchone()
            if row:
                db.execute('INSERT INTO pulse_snapshots VALUES (?, ?) ON CONFLICT(scope) DO UPDATE SET payload=excluded.payload',
                           (row[0], payload))

    def fail(self, job_id: str, message: str):
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute("UPDATE pulse_updates SET status='failed', error=? WHERE id=? AND status IN ('queued', 'running')",
                       (message, job_id))

    def update(self, job_id: str, employee: str) -> dict | None:
        with closing(sqlite3.connect(self.database)) as db:
            row = db.execute('SELECT status, model, version, error, result FROM pulse_updates WHERE id=? AND employee=?',
                             (job_id, employee)).fetchone()
        if row is None:
            return None
        status, model, version, error, result = row
        return {'id': job_id, 'status': status, 'model': model, 'version': version,
                'error': error, 'snapshot': json.loads(result) if result else None}
