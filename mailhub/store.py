"""Shared state: one SQLite database used by every client process."""
import json
import os
import sqlite3
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from .errors import MailHubError
from .i18n import tr

SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts(
  alias TEXT PRIMARY KEY, provider TEXT NOT NULL, address TEXT NOT NULL UNIQUE, settings TEXT NOT NULL,
  can_read INTEGER NOT NULL, can_draft INTEGER NOT NULL, can_send INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS roots(path TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS staged(
  id TEXT PRIMARY KEY, name TEXT NOT NULL, sha256 TEXT NOT NULL, size INTEGER NOT NULL, stored TEXT NOT NULL,
  source TEXT NOT NULL, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS drafts(
  id TEXT PRIMARY KEY, version INTEGER NOT NULL, account TEXT NOT NULL, mode TEXT NOT NULL, source_ref TEXT,
  thread TEXT NOT NULL, to_ TEXT NOT NULL, cc TEXT NOT NULL, bcc TEXT NOT NULL, subject TEXT NOT NULL, body TEXT NOT NULL,
  attachments TEXT NOT NULL, message_id TEXT NOT NULL, remote_id TEXT, remote_rev TEXT, synced INTEGER NOT NULL,
  sync_note TEXT, status TEXT NOT NULL, created REAL NOT NULL, updated REAL NOT NULL, updated_by TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sends(
  op_id TEXT PRIMARY KEY, draft_id TEXT NOT NULL, version INTEGER NOT NULL, state TEXT NOT NULL, fingerprint TEXT NOT NULL,
  message_id TEXT NOT NULL, provider_id TEXT, detail TEXT, attempts INTEGER NOT NULL, created REAL NOT NULL, updated REAL NOT NULL,
  UNIQUE(draft_id, version));
CREATE TABLE IF NOT EXISTS events(ts REAL NOT NULL, client TEXT NOT NULL, action TEXT NOT NULL, account TEXT, draft_id TEXT, detail TEXT);
CREATE TABLE IF NOT EXISTS contacts(address TEXT PRIMARY KEY, name TEXT NOT NULL, note TEXT NOT NULL, updated REAL NOT NULL);
CREATE TABLE IF NOT EXISTS schedules(
  draft_id TEXT PRIMARY KEY, version INTEGER NOT NULL, account TEXT NOT NULL, send_at REAL NOT NULL, max_delay INTEGER NOT NULL,
  instruction TEXT NOT NULL, state TEXT NOT NULL, detail TEXT, updated REAL NOT NULL);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS texts(key TEXT PRIMARY KEY, text TEXT NOT NULL);
"""
ADDED = (("accounts", "can_organize", "INTEGER NOT NULL DEFAULT 1"), ("drafts", "format", "TEXT NOT NULL DEFAULT 'plain'"))
JSON_COLS = {"settings", "thread", "to_", "cc", "bcc", "attachments"}


def home() -> Path:
    # Not under AppData: packaged (MSIX) clients may each get a private, redirected copy of AppData.
    return Path(os.environ.get("MAILHUB_HOME") or Path.home() / ".mailhub")


def iso(ts: float | None) -> str | None:
    return None if ts is None else datetime.fromtimestamp(ts).astimezone().isoformat(timespec="seconds")


class Store:
    def __init__(self, base: Path | None = None, client: str = "unknown"):
        self.base = Path(base or home())
        self.client = client
        for d in ("staging", "locks", "downloads"):
            (self.base / d).mkdir(parents=True, exist_ok=True)
        with self.tx() as c:
            for stmt in SCHEMA.split(";"):
                if stmt.strip():
                    c.execute(stmt)
            for table, col, kind in ADDED:  # databases made by 0.1
                if col not in {r["name"] for r in c.execute(f"PRAGMA table_info({table})")}:
                    c.execute(f"ALTER TABLE {table} ADD COLUMN {col} {kind}")

    def _connect(self):
        c = sqlite3.connect(self.base / "mailhub.sqlite3", timeout=20, isolation_level=None)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA synchronous=FULL")
        return c

    @contextmanager
    def tx(self):
        """A write transaction. IMMEDIATE takes the write lock first, so read-then-write is atomic across processes."""
        c = self._connect()
        try:
            c.execute("BEGIN IMMEDIATE")
            yield c
            c.execute("COMMIT")
        except BaseException:
            if c.in_transaction:
                c.execute("ROLLBACK")
            raise
        finally:
            c.close()

    @staticmethod
    def _row(r):
        return None if r is None else {k: json.loads(r[k]) if k in JSON_COLS else r[k] for k in r.keys()}

    def all(self, sql, *args):
        c = self._connect()
        try:
            return [self._row(r) for r in c.execute(sql, args).fetchall()]
        finally:
            c.close()

    def one(self, sql, *args):
        rows = self.all(sql, *args)
        return rows[0] if rows else None

    @staticmethod
    def put(c, table, row):
        vals = [json.dumps(v, ensure_ascii=False) if k in JSON_COLS else v for k, v in row.items()]
        c.execute(f"INSERT INTO {table}({','.join(row)}) VALUES({','.join('?' * len(row))})", vals)

    @staticmethod
    def update(c, table, key, value, row):
        vals = [json.dumps(v, ensure_ascii=False) if k in JSON_COLS else v for k, v in row.items()]
        c.execute(f"UPDATE {table} SET {','.join(k + '=?' for k in row)} WHERE {key}=?", [*vals, value])

    def setting(self, key, default=None):
        r = self.one("SELECT value FROM settings WHERE key=?", key)
        return json.loads(r["value"]) if r else default

    def set_setting(self, key, value):
        with self.tx() as c:
            c.execute("INSERT OR REPLACE INTO settings VALUES(?,?)", (key, json.dumps(value, ensure_ascii=False)))

    def log(self, c, action, account=None, draft_id=None, detail=None):
        """Audit trail. Metadata only: never message bodies, subjects or credentials."""
        c.execute("INSERT INTO events VALUES(?,?,?,?,?,?)", (time.time(), self.client, action, account, draft_id, detail))

    def account(self, alias, permission=None):
        a = self.one("SELECT * FROM accounts WHERE alias=?", alias)
        if not a:
            names = ", ".join(x["alias"] for x in self.all("SELECT alias FROM accounts ORDER BY alias")) or "(none)"
            raise MailHubError(tr("没有名为 {0!r} 的账号。已配置：{1}", alias, names))
        if permission and not a[f"can_{permission}"]:
            word = {"read": tr("读取"), "draft": tr("存草稿"), "send": tr("发送"), "organize": tr("整理")}[permission]
            raise MailHubError(tr("账号 {0} 未开放{1}权限。请用户在本机运行：mailhub allow {2} {3} on", alias, word, alias, permission))
        return a
