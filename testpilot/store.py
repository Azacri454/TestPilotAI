"""SQLite event journal and saved session settings."""

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4


class Store:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as db:
            db.executescript("""
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS runs (
                    id TEXT PRIMARY KEY, created TEXT NOT NULL,
                    status TEXT NOT NULL, config TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS events (
                    seq INTEGER PRIMARY KEY, run TEXT NOT NULL,
                    kind TEXT NOT NULL, data TEXT NOT NULL, created TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS events_run ON events(run, seq);
                CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, data TEXT NOT NULL);
            """)

    @contextmanager
    def connection(self):
        db = sqlite3.connect(self.path, timeout=15)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def create(self, config):
        run = uuid4().hex
        with self.connection() as db:
            db.execute("INSERT INTO runs VALUES (?, ?, ?, ?)", (run, now(), "queued", json.dumps(config)))
        return run

    def status(self, run, status):
        with self.connection() as db:
            db.execute("UPDATE runs SET status=? WHERE id=?", (status, run))

    def add(self, run, kind, **data):
        with self.connection() as db:
            db.execute("INSERT INTO events(run, kind, data, created) VALUES (?, ?, ?, ?)",
                       (run, kind, json.dumps(data), now()))

    def events(self, run, after=0):
        with self.connection() as db:
            rows = db.execute("SELECT * FROM events WHERE run=? AND seq>? ORDER BY seq", (run, after))
            return [{**dict(row), "data": json.loads(row["data"])} for row in rows]

    def runs(self):
        with self.connection() as db:
            return [{**dict(row), "config": json.loads(row["config"])}
                    for row in db.execute("SELECT * FROM runs ORDER BY created DESC")]

    def setting(self, key, default=None):
        with self.connection() as db:
            row = db.execute("SELECT data FROM settings WHERE key=?", (key,)).fetchone()
            return json.loads(row["data"]) if row else default

    def save(self, key, value):
        with self.connection() as db:
            db.execute("INSERT OR REPLACE INTO settings VALUES (?, ?)", (key, json.dumps(value)))


def now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")
