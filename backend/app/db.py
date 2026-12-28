"""SQLite (WAL) with explicit, versioned migrations."""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from typing import Any, Iterable

from .protected import redact, redact_obj

MIGRATIONS = [
"""
CREATE TABLE users(id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL, pw_hash TEXT NOT NULL,
  role TEXT NOT NULL CHECK(role IN('admin','user')), created_at REAL NOT NULL, disabled INTEGER NOT NULL DEFAULT 0);
CREATE TABLE sessions(id_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id),
  csrf TEXT NOT NULL, created_at REAL NOT NULL, expires_at REAL NOT NULL);
CREATE INDEX idx_sessions_exp ON sessions(expires_at);
CREATE TABLE projects(id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, root TEXT NOT NULL,
  technologies TEXT NOT NULL DEFAULT '[]', is_git INTEGER NOT NULL DEFAULT 0, created_by INTEGER REFERENCES users(id), created_at REAL NOT NULL);
CREATE TABLE project_permissions(project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  user_id INTEGER NOT NULL REFERENCES users(id), level TEXT NOT NULL CHECK(level IN('read','submit','approve')),
  PRIMARY KEY(project_id,user_id));
CREATE TABLE tasks(id TEXT PRIMARY KEY, project_id INTEGER NOT NULL REFERENCES projects(id), user_id INTEGER NOT NULL REFERENCES users(id),
  prompt TEXT NOT NULL, state TEXT NOT NULL, settings TEXT NOT NULL DEFAULT '{}', summary TEXT, error TEXT,
  deletions TEXT NOT NULL DEFAULT '[]', stats TEXT NOT NULL DEFAULT '{}',
  created_at REAL NOT NULL, updated_at REAL NOT NULL, finished_at REAL);
CREATE INDEX idx_tasks_state ON tasks(state); CREATE INDEX idx_tasks_project ON tasks(project_id, created_at);
CREATE TABLE task_events(seq INTEGER PRIMARY KEY AUTOINCREMENT, task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
  ts REAL NOT NULL, kind TEXT NOT NULL, message TEXT NOT NULL, data TEXT NOT NULL DEFAULT '{}');
CREATE INDEX idx_events_task ON task_events(task_id, seq);
CREATE TABLE tool_executions(id INTEGER PRIMARY KEY AUTOINCREMENT, task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
  ts REAL NOT NULL, tool TEXT NOT NULL, args TEXT NOT NULL, decision TEXT NOT NULL, ok INTEGER NOT NULL,
  duration_ms INTEGER NOT NULL DEFAULT 0, output_preview TEXT NOT NULL DEFAULT '');
CREATE INDEX idx_tool_task ON tool_executions(task_id);
CREATE TABLE snapshots(task_id TEXT PRIMARY KEY REFERENCES tasks(id) ON DELETE CASCADE, path TEXT NOT NULL,
  manifest TEXT NOT NULL, fingerprint TEXT NOT NULL, files INTEGER NOT NULL, bytes INTEGER NOT NULL, skipped TEXT NOT NULL DEFAULT '[]', created_at REAL NOT NULL);
CREATE TABLE workspaces(task_id TEXT PRIMARY KEY REFERENCES tasks(id) ON DELETE CASCADE, path TEXT NOT NULL,
  created_at REAL NOT NULL, removed_at REAL);
CREATE TABLE artifacts(id INTEGER PRIMARY KEY AUTOINCREMENT, task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
  kind TEXT NOT NULL, ts REAL NOT NULL, content TEXT NOT NULL);
CREATE TABLE diffs(task_id TEXT PRIMARY KEY REFERENCES tasks(id) ON DELETE CASCADE, changeset TEXT NOT NULL,
  patch TEXT NOT NULL, digest TEXT NOT NULL, risks TEXT NOT NULL DEFAULT '[]', created_at REAL NOT NULL);
CREATE TABLE approvals(id INTEGER PRIMARY KEY AUTOINCREMENT, task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
  user_id INTEGER NOT NULL REFERENCES users(id), decision TEXT NOT NULL CHECK(decision IN('approve','reject')),
  diff_digest TEXT NOT NULL, ts REAL NOT NULL, note TEXT NOT NULL DEFAULT '');
CREATE TABLE model_configs(id INTEGER PRIMARY KEY, name TEXT NOT NULL, endpoint TEXT NOT NULL, params TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 0, created_at REAL NOT NULL);
CREATE TABLE runtime_health(id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, component TEXT NOT NULL, status TEXT NOT NULL, detail TEXT NOT NULL);
CREATE TABLE audit_events(id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, user_id INTEGER, action TEXT NOT NULL,
  target TEXT NOT NULL DEFAULT '', outcome TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '{}');
CREATE INDEX idx_audit_ts ON audit_events(ts);
""",
"""
ALTER TABLE projects ADD COLUMN source_id TEXT;
CREATE TABLE publications(bundle_id TEXT PRIMARY KEY, task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE, ts REAL NOT NULL, status TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '');
""",
"""
CREATE TABLE user_mfa(user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE, secret TEXT NOT NULL, last_counter INTEGER NOT NULL DEFAULT 0,
  recovery TEXT NOT NULL DEFAULT '[]', enrolled_at REAL NOT NULL);
"""
]


class DB:
    def __init__(self, path):
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.path = str(path)
        self._local = threading.local()
        self.migrate()

    def conn(self) -> sqlite3.Connection:
        c = getattr(self._local, "c", None)
        if c is None:
            c = sqlite3.connect(self.path, timeout=15, isolation_level=None, check_same_thread=False)
            c.row_factory = sqlite3.Row
            c.execute("PRAGMA journal_mode=WAL"); c.execute("PRAGMA foreign_keys=ON")
            c.execute("PRAGMA busy_timeout=15000")
            self._local.c = c
        return c

    def migrate(self):
        c = self.conn()
        v = c.execute("PRAGMA user_version").fetchone()[0]
        for i, sql in enumerate(MIGRATIONS[v:], start=v + 1):
            c.executescript("BEGIN;" + sql + f"PRAGMA user_version={i};COMMIT;")
        import os
        os.chmod(self.path, 0o600)

    def q(self, sql: str, args: Iterable = ()) -> list[sqlite3.Row]:
        return self.conn().execute(sql, tuple(args)).fetchall()

    def one(self, sql: str, args: Iterable = ()):
        return self.conn().execute(sql, tuple(args)).fetchone()

    def x(self, sql: str, args: Iterable = ()) -> int:
        return self.conn().execute(sql, tuple(args)).lastrowid

    def audit(self, user_id, action: str, target: str = "", outcome: str = "ok", **detail: Any):
        self.x("INSERT INTO audit_events(ts,user_id,action,target,outcome,detail) VALUES(?,?,?,?,?,?)",
               (time.time(), user_id, redact(action)[:200], redact(target)[:300], outcome, json.dumps(redact_obj(detail), default=str)[:2000]))

    def event(self, task_id: str, kind: str, message: str, **data: Any) -> int:
        return self.x("INSERT INTO task_events(task_id,ts,kind,message,data) VALUES(?,?,?,?,?)",
                      (task_id, time.time(), kind, redact(message)[:2000], json.dumps(redact_obj(data), default=str)[:8000]))
