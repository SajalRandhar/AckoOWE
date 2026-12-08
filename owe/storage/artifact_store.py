"""SQLite implementation of the common versioned agent-artifact store.

Indexed identity/status columns coexist with JSON payloads containing structured
graphs or unstructured notes. Production can implement the same API on PostgreSQL.
"""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path


class ArtifactStore:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS artifact_names (
                    kind TEXT NOT NULL, identity TEXT NOT NULL, name TEXT NOT NULL,
                    name_key TEXT NOT NULL, PRIMARY KEY(kind, identity), UNIQUE(kind, name_key)
                );
                CREATE TABLE IF NOT EXISTS artifact_versions (
                    row_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    kind TEXT NOT NULL, identity TEXT NOT NULL, version INTEGER NOT NULL,
                    status TEXT NOT NULL, digest TEXT NOT NULL, payload_json TEXT NOT NULL,
                    created_at REAL NOT NULL, updated_at REAL NOT NULL,
                    UNIQUE(kind, identity, version),
                    FOREIGN KEY(kind, identity) REFERENCES artifact_names(kind, identity)
                );
                CREATE INDEX IF NOT EXISTS artifact_versions_lookup
                    ON artifact_versions(kind, identity, version DESC);
            ''')

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        try:
            db.row_factory = sqlite3.Row
            db.execute('PRAGMA foreign_keys=ON')
            db.execute('PRAGMA busy_timeout=10000')
            db.execute('PRAGMA journal_mode=WAL')
            with db:
                yield db
        finally:
            db.close()

    @staticmethod
    def _key(name):
        key = ' '.join(name.split()).casefold()
        if not key:
            raise ValueError('Artifact name is required')
        return key

    @staticmethod
    def _record(row):
        payload = json.loads(row['payload_json'])
        nodes = payload.get('states', []) if isinstance(payload, dict) else []
        return dict(id=f'A-{row["row_id"]:06d}', kind=row['kind'], identity=row['identity'],
                    name=row['name'], version=row['version'], status=row['status'], digest=row['digest'],
                    saved_t=row['created_at'], updated_t=row['updated_at'],
                    sha=payload.get('sha', '') if isinstance(payload, dict) else '',
                    nodes=len(nodes), saved_nodes=sum(n.get('draft_status') == 'saved' for n in nodes),
                    snapshot=payload)

    def create_version(self, *, kind, identity, name, status, digest, payload, at, replace=None):
        if not kind or not identity or not digest:
            raise ValueError('Artifact kind, identity and digest are required')
        encoded = json.dumps(payload, sort_keys=True)
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            db.execute('INSERT OR IGNORE INTO artifact_names(kind,identity,name,name_key) VALUES(?,?,?,?)',
                       (kind, identity, name, self._key(name)))
            owner = db.execute('SELECT identity,name_key FROM artifact_names WHERE kind=? AND identity=?',
                               (kind, identity)).fetchone()
            if owner is None or owner['name_key'] != self._key(name):
                raise ValueError('Journey name must be unique and stable for its identity')
            if replace is not None:
                updated = db.execute('''UPDATE artifact_versions SET status='archived',updated_at=?
                    WHERE row_id=? AND kind=? AND identity=? AND status IN ('saved_draft','approved')''',
                    (at, self._row_id(replace), kind, identity))
                if updated.rowcount != 1:
                    raise ValueError('Only a saved, unpublished version of the same journey can be replaced.')
            next_version = db.execute('SELECT COALESCE(MAX(version),0)+1 FROM artifact_versions WHERE kind=? AND identity=?',
                                      (kind, identity)).fetchone()[0]
            cursor = db.execute('INSERT INTO artifact_versions(kind,identity,version,status,digest,payload_json,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)',
                                (kind, identity, next_version, status, digest, encoded, at, at))
            if replace is not None:
                snapshot = {**payload, 'journeybook_id': f'A-{cursor.lastrowid:06d}'}
                db.execute('UPDATE artifact_versions SET payload_json=? WHERE row_id=?',
                           (json.dumps(snapshot, sort_keys=True), cursor.lastrowid))
            row = db.execute('SELECT v.*, n.name FROM artifact_versions v JOIN artifact_names n USING(kind,identity) WHERE row_id=?',
                             (cursor.lastrowid,)).fetchone()
            return self._record(row)

    def update(self, artifact_id, *, status, payload, at):
        row_id = self._row_id(artifact_id)
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            old = db.execute('SELECT status FROM artifact_versions WHERE row_id=?', (row_id,)).fetchone()
            if not old:
                raise KeyError(artifact_id)
            allowed = {'saved_draft': {'saved_draft', 'approved'}, 'approved': {'approved', 'published'},
                       'published': {'published'}}
            if status not in allowed.get(old['status'], set()):
                raise ValueError(f'Invalid artifact status transition {old["status"]} → {status}')
            db.execute('UPDATE artifact_versions SET status=?,payload_json=?,updated_at=? WHERE row_id=?',
                       (status, json.dumps(payload, sort_keys=True), at, row_id))

    @staticmethod
    def _row_id(artifact_id):
        if not isinstance(artifact_id, str) or not artifact_id.startswith('A-') or not artifact_id[2:].isdigit():
            raise ValueError('Invalid artifact ID')
        return int(artifact_id[2:])

    def list(self, kind):
        with self.connect() as db:
            rows = db.execute("SELECT v.*, n.name FROM artifact_versions v JOIN artifact_names n USING(kind,identity) WHERE v.kind=? AND v.status <> 'archived' ORDER BY row_id",
                              (kind,)).fetchall()
            return [self._record(row) for row in rows]

    def get(self, artifact_id):
        with self.connect() as db:
            row = db.execute('SELECT v.*, n.name FROM artifact_versions v JOIN artifact_names n USING(kind,identity) WHERE row_id=?',
                             (self._row_id(artifact_id),)).fetchone()
            return self._record(row) if row else None
