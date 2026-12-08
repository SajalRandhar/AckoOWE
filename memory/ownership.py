import json
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path


class OwnershipDraftStore:
    def __init__(self, database: Path):
        self.database = database
        with closing(sqlite3.connect(database)) as db, db:
            db.execute('''CREATE TABLE IF NOT EXISTS ownership_drafts (
                employee_id TEXT NOT NULL, issue_id TEXT NOT NULL, cluster_path TEXT NOT NULL,
                payload TEXT NOT NULL, PRIMARY KEY (employee_id, issue_id, cluster_path)
            )''')

    def list_for(self, employee_id: str) -> list[dict]:
        with closing(sqlite3.connect(self.database)) as db:
            return [json.loads(row[0]) for row in db.execute(
                'SELECT payload FROM ownership_drafts WHERE employee_id = ?', (employee_id,),
            )]

    def get(self, employee_id: str, issue_id: str, path: list[str]) -> dict | None:
        with closing(sqlite3.connect(self.database)) as db:
            row = db.execute('SELECT payload FROM ownership_drafts WHERE employee_id=? AND issue_id=? AND cluster_path=?',
                             (employee_id, issue_id, json.dumps(path))).fetchone()
        return json.loads(row[0]) if row else None

    def save(self, employee_id: str, draft: dict) -> dict:
        payload = {**draft, 'status': 'draft', 'updated_at': datetime.now(timezone.utc).isoformat()}
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute('''INSERT INTO ownership_drafts VALUES (?, ?, ?, ?)
                ON CONFLICT(employee_id, issue_id, cluster_path) DO UPDATE SET payload = excluded.payload''',
                (employee_id, draft['issue_id'], json.dumps(draft['path']), json.dumps(payload)),
            )
        return payload
