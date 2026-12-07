import json
import sqlite3
from contextlib import closing
from uuid import uuid4


class TraceConversations:
    def __init__(self, path):
        self.path = path
        with closing(sqlite3.connect(path)) as db, db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS trace_turns (
                    sequence INTEGER PRIMARY KEY, id TEXT UNIQUE NOT NULL, run_id TEXT NOT NULL,
                    owner_id TEXT NOT NULL, state TEXT NOT NULL, question TEXT NOT NULL,
                    configuration TEXT NOT NULL, reply TEXT
                );
                CREATE INDEX IF NOT EXISTS trace_turn_history ON trace_turns(owner_id, run_id, sequence);
                CREATE UNIQUE INDEX IF NOT EXISTS trace_one_pending_turn
                    ON trace_turns(owner_id, run_id) WHERE state='pending';
                CREATE TABLE IF NOT EXISTS trace_turn_activity (
                    sequence INTEGER PRIMARY KEY, turn_id TEXT NOT NULL REFERENCES trace_turns(id),
                    step TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS trace_turn_activity_by_turn ON trace_turn_activity(turn_id, sequence);
                INSERT INTO trace_turn_activity(turn_id, step)
                    SELECT id, '{"title":"Trace interrupted","detail":"The server restarted before the reply was saved.","status":"stopped"}'
                    FROM trace_turns WHERE state='pending';
                UPDATE trace_turns SET state='failed' WHERE state='pending';
            ''')

    def recent(self, owner_id, run_id, limit=100):
        with closing(sqlite3.connect(self.path)) as db:
            rows = db.execute('''SELECT id, state, question, configuration, reply FROM trace_turns
                WHERE owner_id=? AND run_id=? ORDER BY sequence DESC LIMIT ?''', (owner_id, run_id, limit)).fetchall()
            activity = {row[0]: [] for row in rows}
            if activity:
                placeholders = ','.join('?' for _ in activity)
                for id_, step in db.execute(f'''SELECT turn_id, step FROM trace_turn_activity
                        WHERE turn_id IN ({placeholders}) ORDER BY sequence''', tuple(activity)):
                    activity[id_].append(json.loads(step))
        return [{'id': id_, 'state': state, 'question': question, 'configuration': json.loads(configuration),
                 'reply': json.loads(reply) if reply else None, 'activity': activity[id_]}
                for id_, state, question, configuration, reply in reversed(rows)]

    def begin(self, owner_id, run_id, question, configuration):
        id_ = uuid4().hex
        with closing(sqlite3.connect(self.path)) as db, db:
            row = db.execute('''INSERT INTO trace_turns(id, run_id, owner_id, state, question, configuration)
                VALUES (?, ?, ?, 'pending', ?, ?) ON CONFLICT DO NOTHING RETURNING id''',
                (id_, run_id, owner_id, question, json.dumps(configuration))).fetchone()
        return row[0] if row else None

    def record(self, turn_id, title, detail, status='complete', links=()):
        step = {'title': title, 'detail': detail, 'status': status}
        if links:
            step['links'] = links
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('INSERT INTO trace_turn_activity(turn_id, step) VALUES (?, ?)', (turn_id, json.dumps(step)))

    def finish(self, id_, reply=None):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("UPDATE trace_turns SET state=?, reply=? WHERE id=? AND state='pending'",
                       ('complete' if reply else 'failed', json.dumps(reply) if reply else None, id_))
