"""SQLite event journal and saved session settings."""

import hashlib
import hmac
import json
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from .model import staging_origin, staging_origins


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
                CREATE INDEX IF NOT EXISTS summary_run ON events(run) WHERE kind='summary';
                CREATE TABLE IF NOT EXISTS staging_admin (
                    id INTEGER PRIMARY KEY CHECK(id = 1), digest BLOB NOT NULL
                );
                CREATE TABLE IF NOT EXISTS staging_targets (
                    origin TEXT PRIMARY KEY, revision TEXT, changed TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS access_requests (
                    id TEXT PRIMARY KEY, origin TEXT NOT NULL, scope TEXT NOT NULL,
                    created TEXT NOT NULL, status TEXT NOT NULL, decided TEXT
                );
                CREATE UNIQUE INDEX IF NOT EXISTS one_pending_access ON access_requests(origin, scope)
                    WHERE status='pending';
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

    def issue_admin_key(self, *, rotate=False):
        """Local operator bootstrap only. Never exposed as a browser callback."""
        key = secrets.token_urlsafe(32)
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            if not rotate and db.execute("SELECT 1 FROM staging_admin").fetchone():
                raise ValueError("An administrator key already exists. Use --rotate to replace it.")
            db.execute("INSERT OR REPLACE INTO staging_admin VALUES (1, ?)",
                       (hashlib.sha256(key.encode()).digest(),))
        return key

    @staticmethod
    def _check_admin(db, key):
        row = db.execute("SELECT digest FROM staging_admin WHERE id=1").fetchone()
        if not row or not hmac.compare_digest(row["digest"], hashlib.sha256(key.encode()).digest()):
            raise ValueError("Invalid administrator key or no key provisioned.")

    @staticmethod
    def _grants(db):
        grants = dict.fromkeys(staging_origins(), "environment")
        for row in db.execute("SELECT origin, revision FROM staging_targets"):
            # A revocation also masks any legacy environment entry.
            if row["revision"]:
                grants[row["origin"]] = row["revision"]
            else:
                grants.pop(row["origin"], None)
        return grants

    def staging_grants(self):
        with self.connection() as db:
            return self._grants(db)

    def request_access(self, target, scope, *, confirmed=False):
        site = staging_origin(target)
        if scope not in ("functional", "multi") or confirmed is not True:
            raise ValueError("Confirm your authority to request testing on this deployment.")
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            grant = self._grants(db).get(site)
            if grant and (scope == "functional" or grant.startswith("multi:")):
                raise ValueError("This access is already available.")
            if db.execute("SELECT 1 FROM access_requests WHERE origin=? AND scope=? AND status='pending'",
                          (site, scope)).fetchone():
                raise ValueError("This request is already pending.")
            if db.execute("SELECT count(*) FROM access_requests WHERE datetime(created) >= datetime('now','-1 hour')"
                          ).fetchone()[0] >= 50:
                raise ValueError("Request limit reached. Try again later.")
            request_id = uuid4().hex
            db.execute("INSERT INTO access_requests VALUES (?,?,?,?,'pending',NULL)",
                       (request_id, site, scope, now()))
            return request_id

    def access_status(self, request_id):
        with self.connection() as db:
            row = db.execute("SELECT status FROM access_requests WHERE id=?", (request_id,)).fetchone()
            return row[0] if row else None

    def access_inbox(self, key):
        with self.connection() as db:
            self._check_admin(db, key)
            return [dict(row) for row in db.execute(
                "SELECT * FROM access_requests WHERE status='pending' ORDER BY created")]

    def decide_access(self, key, request_id, decision, *, verified=False):
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            self._check_admin(db, key)
            row = db.execute("SELECT * FROM access_requests WHERE id=? AND status='pending'",
                             (request_id,)).fetchone()
            if not row or decision not in ("approved", "rejected"):
                raise ValueError("This request is no longer available.")
            site = staging_origin(row["origin"])
            if decision == "approved":
                if verified is not True:
                    raise ValueError("Verify authorization and the requested scope first.")
                self._set_scope(db, site, "allow_multi" if row["scope"] == "multi" else "register")
            db.execute("UPDATE access_requests SET status=?, decided=? WHERE id=?", (decision, now(), request_id))

    def manage_staging(self, key, action="list", target="", *, confirmed=False):
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE" if action != "list" else "BEGIN")
            self._check_admin(db, key)
            grants = self._grants(db)
            if action == "list":
                return grants
            if action not in {"register", "remove", "allow_multi", "disable_multi"} or confirmed is not True:
                raise ValueError("Explicitly confirm this staging change.")
            site = staging_origin(target)
            if action == "register" and site in grants:
                raise ValueError("That origin is already authorized.")
            if action != "register" and site not in grants:
                raise ValueError("That origin is not registered.")
            self._set_scope(db, site, action)
            return self._grants(db)

    @staticmethod
    def _set_scope(db, site, action):
        revision = uuid4().hex if action != "remove" else None
        if action == "allow_multi":
            revision = "multi:" + revision
        db.execute("INSERT OR REPLACE INTO staging_targets VALUES (?, ?, ?)", (site, revision, now()))
        db.execute("UPDATE access_requests SET status='superseded', decided=? WHERE origin=? AND status='pending' "
                   "AND (scope='functional' OR ? != 'register')", (now(), site, action))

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

    def dashboard_summaries(self, runs):
        """Fetch just the last summary per session using the partial summary index."""
        with self.connection() as db:
            rows = db.execute("""
                SELECT run, data FROM events WHERE seq IN (
                    SELECT MAX(seq) FROM events WHERE kind='summary' GROUP BY run
                )
            """)
            latest = {row["run"]: row["data"] for row in rows}
        return [json.loads(latest[row["id"]]) for row in runs
                if row["id"] in latest and not row["config"].get("benchmark")]

    def lab_runs(self, kind):
        """Sessions with recorded primary lab results, including older missions."""
        with self.connection() as db:
            return {row["run"] for row in db.execute("""
                SELECT DISTINCT run FROM events WHERE kind='result'
                AND json_extract(data,'$.scenario.kind')=?
            """, (kind,))}

    def runs(self):
        with self.connection() as db:
            # Older workers called an empty queue a success even after a failed
            # entry. Correct the read model without rewriting archived evidence.
            rows = db.execute("""
                SELECT r.*, EXISTS (
                    SELECT 1 FROM events e WHERE e.run = r.id AND e.kind = 'summary'
                    AND json_extract(e.data, '$.visited') = 0
                    AND json_extract(e.data, '$.tests') = 1
                    AND json_extract(e.data, '$.inconclusive') = 1
                    AND json_extract(e.data, '$.sequence[0]') = 'entry'
                    AND json_extract(e.data, '$.finish_reason') = 'exploration_exhausted'
                ) AS empty_entry FROM runs r ORDER BY created DESC
            """)
            runs = []
            for row in rows:
                item = dict(row)
                item["config"] = json.loads(item["config"])
                if item.pop("empty_entry") and item["status"] == "complete" and not item["config"].get("benchmark"):
                    item.update(status="error", legacy_entry_failure=True)
                runs.append(item)
            return runs

    def setting(self, key, default=None):
        with self.connection() as db:
            row = db.execute("SELECT data FROM settings WHERE key=?", (key,)).fetchone()
            return json.loads(row["data"]) if row else default

    def save(self, key, value):
        with self.connection() as db:
            db.execute("INSERT OR REPLACE INTO settings VALUES (?, ?)", (key, json.dumps(value)))


def now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")
