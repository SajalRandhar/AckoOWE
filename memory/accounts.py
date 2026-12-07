import hashlib
import json
import secrets
import sqlite3
import time
from contextlib import closing
from dataclasses import asdict
from pathlib import Path

from core.identity import Principal


class Accounts:
    def __init__(self, database: Path):
        self.database = database
        with closing(self.connect()) as db, db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS sign_in (state TEXT PRIMARY KEY, nonce TEXT NOT NULL,
                    verifier TEXT NOT NULL, expires INTEGER NOT NULL, destination TEXT NOT NULL DEFAULT '');
                CREATE TABLE IF NOT EXISTS sessions (digest TEXT PRIMARY KEY, principal TEXT NOT NULL,
                    expires INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS connection_checks (
                    principal_id TEXT NOT NULL, binding TEXT NOT NULL, status TEXT NOT NULL, checked_at INTEGER NOT NULL,
                    PRIMARY KEY (principal_id, binding));
                CREATE TABLE IF NOT EXISTS model_credentials (principal_id TEXT PRIMARY KEY,
                    ciphertext BLOB NOT NULL, models TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS external_model_credentials (
                    principal_id TEXT NOT NULL, provider TEXT NOT NULL, ciphertext BLOB NOT NULL, models TEXT NOT NULL,
                    PRIMARY KEY (principal_id, provider));
                CREATE TABLE IF NOT EXISTS model_provider_preferences (
                    principal_id TEXT PRIMARY KEY, provider TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS model_preferences (principal_id TEXT PRIMARY KEY, model TEXT NOT NULL);
            ''')
            if 'destination' not in {column[1] for column in db.execute('PRAGMA table_info(sign_in)')}:
                db.execute("ALTER TABLE sign_in ADD COLUMN destination TEXT NOT NULL DEFAULT ''")

    def connect(self):
        return sqlite3.connect(self.database)

    @staticmethod
    def digest(value: str) -> str:
        return hashlib.sha256(value.encode()).hexdigest()

    def begin(self, destination: str = '') -> tuple[str, str, str]:
        state, nonce, verifier = (secrets.token_urlsafe(32) for _ in range(3))
        with closing(self.connect()) as db, db:
            db.execute('DELETE FROM sign_in WHERE expires <= ?', (int(time.time()),))
            db.execute('INSERT INTO sign_in (state, nonce, verifier, expires, destination) VALUES (?, ?, ?, ?, ?)',
                       (self.digest(state), nonce, verifier, int(time.time()) + 600, destination))
        return state, nonce, verifier

    def consume(self, state: str) -> tuple[str, str, str] | None:
        with closing(self.connect()) as db, db:
            return db.execute('DELETE FROM sign_in WHERE state = ? AND expires > ? RETURNING nonce, verifier, destination',
                              (self.digest(state), int(time.time()))).fetchone()

    def session(self, principal: Principal, ttl: int) -> str:
        token = secrets.token_urlsafe(32)
        with closing(self.connect()) as db, db:
            db.execute('DELETE FROM sessions WHERE expires <= ?', (int(time.time()),))
            db.execute('INSERT INTO sessions VALUES (?, ?, ?)',
                       (self.digest(token), json.dumps(asdict(principal)), int(time.time()) + ttl))
        return token

    def principal(self, token: str) -> Principal | None:
        with closing(self.connect()) as db:
            row = db.execute('SELECT principal FROM sessions WHERE digest = ? AND expires > ?',
                             (self.digest(token), int(time.time()))).fetchone()
        return Principal(**json.loads(row[0])) if row else None

    def end(self, token: str):
        with closing(self.connect()) as db, db:
            db.execute('DELETE FROM sessions WHERE digest = ?', (self.digest(token),))

    def record_connection_check(self, principal_id: str, binding: str, status: str):
        with closing(self.connect()) as db, db:
            db.execute('INSERT INTO connection_checks VALUES (?, ?, ?, ?) ON CONFLICT(principal_id,binding) '
                       'DO UPDATE SET status=excluded.status, checked_at=excluded.checked_at',
                       (principal_id, binding, status, int(time.time())))

    def begin_managed_check(self, identity: str, binding: str) -> bool:
        now = int(time.time())
        with closing(self.connect()) as db, db:
            result = db.execute(
                'INSERT INTO connection_checks VALUES (?, ?, ?, ?) ON CONFLICT(principal_id,binding) '
                'DO UPDATE SET status=excluded.status, checked_at=excluded.checked_at WHERE checked_at < ?',
                (identity, binding, 'checking', now, now - 3600),
            )
        return bool(result.rowcount)

    def connection_check(self, principal_id: str, binding: str) -> str | None:
        with closing(self.connect()) as db:
            row = db.execute('SELECT status, checked_at FROM connection_checks WHERE principal_id=? AND binding=? AND checked_at >= ?',
                             (principal_id, binding, int(time.time()) - 3600)).fetchone()
        if row and row[0] == 'checking' and row[1] < time.time() - 15:
            return 'unavailable'
        return row[0] if row else None

    def save_credential(self, principal_id: str, ciphertext: bytes, models: list[str], provider='bifrost'):
        with closing(self.connect()) as db, db:
            if provider != 'bifrost':
                db.execute('INSERT INTO external_model_credentials VALUES (?, ?, ?, ?) ON CONFLICT(principal_id,provider) '
                           'DO UPDATE SET ciphertext=excluded.ciphertext, models=excluded.models',
                           (principal_id, provider, ciphertext, json.dumps(models)))
                return
            db.execute('INSERT INTO model_credentials VALUES (?, ?, ?) ON CONFLICT(principal_id) '
                       'DO UPDATE SET ciphertext = excluded.ciphertext, models = excluded.models',
                       (principal_id, ciphertext, json.dumps(models)))

    def credential(self, principal_id: str, provider='bifrost') -> tuple[bytes, list[str]] | None:
        with closing(self.connect()) as db:
            if provider == 'bifrost':
                row = db.execute('SELECT ciphertext, models FROM model_credentials WHERE principal_id = ?', (principal_id,)).fetchone()
            else:
                row = db.execute('SELECT ciphertext, models FROM external_model_credentials WHERE principal_id=? AND provider=?',
                                 (principal_id, provider)).fetchone()
        return (row[0], json.loads(row[1])) if row else None

    def remove_credential(self, principal_id: str, provider='bifrost'):
        with closing(self.connect()) as db, db:
            if provider == 'bifrost':
                db.execute('DELETE FROM model_credentials WHERE principal_id = ?', (principal_id,))
            else:
                db.execute('DELETE FROM external_model_credentials WHERE principal_id=? AND provider=?', (principal_id, provider))
            # Keep the chosen provider so a removed key never silently routes work to a different provider.
            db.execute('DELETE FROM model_preferences WHERE principal_id=? AND '
                       '(SELECT provider FROM model_provider_preferences WHERE principal_id=?)=?',
                       (principal_id, principal_id, provider))

    def provider_preference(self, principal_id: str) -> str | None:
        with closing(self.connect()) as db:
            row = db.execute('SELECT provider FROM model_provider_preferences WHERE principal_id=?', (principal_id,)).fetchone()
            return row[0] if row else None

    def model_preference(self, principal_id: str) -> str | None:
        with closing(self.connect()) as db:
            row = db.execute('SELECT model FROM model_preferences WHERE principal_id = ?', (principal_id,)).fetchone()
            return row[0] if row else None

    def prefer_model(self, principal_id: str, model: str, provider='bifrost'):
        with closing(self.connect()) as db, db:
            db.execute('INSERT INTO model_provider_preferences VALUES (?, ?) ON CONFLICT(principal_id) '
                       'DO UPDATE SET provider=excluded.provider', (principal_id, provider))
            db.execute('INSERT INTO model_preferences VALUES (?, ?) ON CONFLICT(principal_id) DO UPDATE SET model = excluded.model',
                       (principal_id, model))
