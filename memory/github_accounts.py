import hashlib
import json
import secrets
import sqlite3
from contextlib import closing
from threading import Lock
from time import time

from integrations.github_trace import GitHubSourceError


class GitHubAccounts:
    def __init__(self, path, encryption_key, identity):
        from cryptography.fernet import Fernet

        self.path = path
        self.vault = Fernet(encryption_key.encode())
        self.identity = identity
        self.lock = Lock()
        with closing(sqlite3.connect(path)) as db, db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS github_authorizations (
                    state TEXT PRIMARY KEY, principal TEXT NOT NULL, session TEXT NOT NULL,
                    verifier TEXT NOT NULL, destination TEXT NOT NULL, expires INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS github_user_grants (
                    principal TEXT PRIMARY KEY, login TEXT NOT NULL, grant BLOB NOT NULL, expires INTEGER NOT NULL,
                    binding TEXT NOT NULL
                );
            ''')

    @property
    def binding(self):
        return f'{self.identity.client_id}:{self.identity.installation_id}'

    @staticmethod
    def digest(value):
        return hashlib.sha256(value.encode()).hexdigest()

    def begin(self, principal, session, destination):
        state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('DELETE FROM github_authorizations WHERE expires<=?', (int(time()),))
            db.execute('INSERT INTO github_authorizations VALUES (?, ?, ?, ?, ?, ?)',
                       (self.digest(state), principal, self.digest(session), verifier, destination, int(time()) + 600))
        return self.identity.authorization_url(state, verifier)

    def consume(self, state, principal, session):
        with closing(sqlite3.connect(self.path)) as db, db:
            return db.execute('''DELETE FROM github_authorizations
                WHERE state=? AND principal=? AND session=? AND expires>?
                RETURNING verifier, destination''', (self.digest(state), principal, self.digest(session), int(time()))).fetchone()

    def save(self, principal, login, grant):
        ciphertext = self.vault.encrypt(json.dumps({key: grant[key] for key in ('access_token', 'refresh_token')}).encode())
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('INSERT OR REPLACE INTO github_user_grants VALUES (?, ?, ?, ?, ?)',
                       (principal, login, ciphertext, int(time()) + grant['expires_in'], self.binding))

    def login(self, principal):
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute('SELECT login FROM github_user_grants WHERE principal=? AND binding=?',
                             (principal, self.binding)).fetchone()
        return row[0] if row else None

    def token(self, principal):
        from cryptography.fernet import InvalidToken

        with self.lock, closing(sqlite3.connect(self.path)) as db:
            row = db.execute('SELECT login, grant, expires FROM github_user_grants WHERE principal=? AND binding=?',
                             (principal, self.binding)).fetchone()
            if not row:
                raise GitHubSourceError('Connect your GitHub account to search ackotech.')
            login, ciphertext, expires = row
            try:
                grant = json.loads(self.vault.decrypt(ciphertext))
                if expires <= time() + 30:
                    grant = self.identity.refresh(grant['refresh_token'])
                    self.save(principal, login, grant)
            except (GitHubSourceError, InvalidToken, ValueError, KeyError):
                with db:
                    db.execute('DELETE FROM github_user_grants WHERE principal=? AND grant=?', (principal, ciphertext))
                raise GitHubSourceError('Your GitHub authorization expired. Connect GitHub again.') from None
            return grant['access_token']
