"""Persistence. SQLite by default (WAL, one transaction per state change).

Every state change goes through :meth:`Store.transition`, which enforces the
approval/hold state machine in :mod:`newsdesk.approval.state` and writes a row to
``decisions`` in the same transaction, so an item's history can always be shown
(``newsdesk inspect <id>``). The publish ledger is written only together with the
PUBLISHED transition.

Postgres: set DATABASE_URL=postgresql://... and install the ``postgres`` extra.
The SQL is kept portable; the Postgres path is not covered by the test suite.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from newsdesk.approval.state import State, check_transition

SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
    id TEXT PRIMARY KEY,
    source TEXT NOT NULL,
    source_type TEXT,
    url TEXT,
    norm_url TEXT,
    title TEXT NOT NULL,
    summary TEXT,
    published_at TEXT,
    fetched_at TEXT NOT NULL,
    state TEXT NOT NULL,
    reason TEXT,
    gate TEXT,
    event_key TEXT,
    canonical_id TEXT,
    story_id TEXT,
    is_update INTEGER DEFAULT 0,
    headline TEXT,
    body TEXT,
    klass TEXT,
    placement TEXT,
    category TEXT,
    tags TEXT,
    tier INTEGER,
    market_impact INTEGER DEFAULT 0,
    llm_attempts INTEGER DEFAULT 0,
    publish_attempts INTEGER DEFAULT 0,
    lock_owner TEXT,
    lock_expires TEXT,
    meta TEXT,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_items_state ON items(state);
CREATE INDEX IF NOT EXISTS idx_items_event ON items(event_key);
CREATE INDEX IF NOT EXISTS idx_items_norm_url ON items(norm_url);
CREATE INDEX IF NOT EXISTS idx_items_fetched ON items(fetched_at);

CREATE TABLE IF NOT EXISTS decisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id TEXT NOT NULL,
    ts TEXT NOT NULL,
    stage TEXT NOT NULL,
    from_state TEXT,
    to_state TEXT,
    gate TEXT,
    reason TEXT,
    detail TEXT
);
CREATE INDEX IF NOT EXISTS idx_decisions_item ON decisions(item_id);

CREATE TABLE IF NOT EXISTS stories (
    id TEXT PRIMARY KEY,
    event_key TEXT,
    item_id TEXT NOT NULL,
    ref TEXT,
    url TEXT,
    headline TEXT,
    region TEXT,
    tier INTEGER,
    published_at TEXT NOT NULL,
    updates INTEGER DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_stories_event ON stories(event_key);

CREATE TABLE IF NOT EXISTS ledger (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id TEXT NOT NULL,
    story_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    ref TEXT,
    adapter TEXT,
    ts TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS seen (
    source TEXT NOT NULL,
    key TEXT NOT NULL,
    first_seen TEXT NOT NULL,
    PRIMARY KEY (source, key)
);

CREATE TABLE IF NOT EXISTS source_health (
    source TEXT PRIMARY KEY,
    last_ok TEXT,
    last_error TEXT,
    last_error_at TEXT,
    consecutive_failures INTEGER DEFAULT 0,
    last_item_at TEXT,
    last_poll TEXT
);

CREATE TABLE IF NOT EXISTS stage_heartbeat (
    stage TEXT PRIMARY KEY,
    last_run TEXT,
    last_ok TEXT,
    last_error TEXT
);

CREATE TABLE IF NOT EXISTS alerts (
    key TEXT PRIMARY KEY,
    kind TEXT,
    message TEXT,
    first_ts TEXT,
    last_sent TEXT,
    pending INTEGER DEFAULT 1,
    resolved INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS locks (
    key TEXT PRIMARY KEY,
    owner TEXT NOT NULL,
    expires TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS calendar_events (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    region TEXT,
    currency TEXT,
    event_type TEXT,
    scheduled_at TEXT NOT NULL,
    impact TEXT,
    actual TEXT,
    forecast TEXT,
    previous TEXT,
    source TEXT,
    fetched_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_cal_time ON calendar_events(scheduled_at);

CREATE TABLE IF NOT EXISTS featured (
    story_id TEXT PRIMARY KEY,
    slot TEXT NOT NULL,
    importance INTEGER,
    since TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS prices (
    symbol TEXT NOT NULL,
    ts TEXT NOT NULL,
    price REAL NOT NULL,
    PRIMARY KEY (symbol, ts)
);

CREATE TABLE IF NOT EXISTS market_moves (
    id TEXT PRIMARY KEY,
    ts TEXT NOT NULL,
    currency TEXT,
    direction TEXT,
    symbols TEXT,
    detail TEXT,
    item_id TEXT,
    status TEXT
);
CREATE INDEX IF NOT EXISTS idx_market_moves_ts ON market_moves(ts);

CREATE TABLE IF NOT EXISTS races (
    key TEXT PRIMARY KEY,
    state TEXT NOT NULL,
    ts TEXT NOT NULL,
    item_id TEXT,
    detail TEXT
);

CREATE TABLE IF NOT EXISTS kv (
    k TEXT PRIMARY KEY,
    v TEXT
);
"""

ITEM_FIELDS = {
    "source",
    "source_type",
    "url",
    "norm_url",
    "title",
    "summary",
    "published_at",
    "fetched_at",
    "state",
    "reason",
    "gate",
    "event_key",
    "canonical_id",
    "story_id",
    "is_update",
    "headline",
    "body",
    "klass",
    "placement",
    "category",
    "tags",
    "tier",
    "market_impact",
    "llm_attempts",
    "publish_attempts",
    "lock_owner",
    "lock_expires",
    "meta",
    "updated_at",
}


def utcnow() -> datetime:
    return datetime.now(UTC)


def iso(dt: datetime | None = None) -> str:
    return (dt or utcnow()).astimezone(UTC).isoformat(timespec="seconds")


def parse_iso(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


class InvalidTransition(RuntimeError):
    pass


class Store:
    def __init__(self, url: str = "sqlite:///data/newsdesk.db"):
        self.url = url
        self._local = threading.local()
        if url.startswith("sqlite:///"):
            self.kind = "sqlite"
            self.path = url[len("sqlite:///") :]
            if self.path != ":memory:":
                Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        elif url.startswith(("postgres://", "postgresql://")):
            self.kind = "postgres"
            self.path = url
        else:
            raise ValueError("database URL must start with sqlite:/// or postgresql://")
        self._shared = None
        if self.kind == "sqlite" and self.path == ":memory:":
            self._shared = self._connect()
        self.init()

    # ── connections ─────────────────────────────────────────────────────────
    def _connect(self):
        if self.kind == "sqlite":
            conn = sqlite3.connect(self.path, timeout=30, check_same_thread=False, isolation_level=None)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("PRAGMA busy_timeout=30000")
            return conn
        try:
            import psycopg  # type: ignore
        except ImportError as e:  # pragma: no cover
            raise RuntimeError("Postgres needs the 'postgres' extra (psycopg)") from e
        return _PgConn(psycopg.connect(self.path, autocommit=True))  # pragma: no cover

    @property
    def conn(self):
        if self._shared is not None:
            return self._shared
        c = getattr(self._local, "conn", None)
        if c is None:
            c = self._connect()
            self._local.conn = c
        return c

    @contextmanager
    def tx(self) -> Iterator[Any]:
        c = self.conn
        c.execute("BEGIN IMMEDIATE" if self.kind == "sqlite" else "BEGIN")
        try:
            yield c
            c.execute("COMMIT")
        except BaseException:
            c.execute("ROLLBACK")
            raise

    def init(self) -> None:
        script = SCHEMA
        if self.kind == "postgres":  # pragma: no cover
            script = script.replace("INTEGER PRIMARY KEY AUTOINCREMENT", "BIGSERIAL PRIMARY KEY")
        for stmt in script.split(";"):
            if stmt.strip():
                self.conn.execute(stmt)

    def q(self, sql: str, args: tuple = ()) -> list[dict]:
        return [dict(r) for r in self.conn.execute(sql, args).fetchall()]

    def one(self, sql: str, args: tuple = ()) -> dict | None:
        r = self.conn.execute(sql, args).fetchone()
        return dict(r) if r else None

    # ── items ───────────────────────────────────────────────────────────────
    def get_item(self, item_id: str) -> dict | None:
        row = self.one("SELECT * FROM items WHERE id = ?", (item_id,))
        return _decode(row) if row else None

    def find_item(self, prefix: str) -> dict | None:
        row = self.get_item(prefix)
        if row:
            return row
        rows = self.q("SELECT id FROM items WHERE id LIKE ? LIMIT 2", (prefix + "%",))
        return self.get_item(rows[0]["id"]) if len(rows) == 1 else None

    def items(self, state: str | None = None, since: datetime | None = None, limit: int = 500) -> list[dict]:
        sql, args = "SELECT * FROM items WHERE 1=1", []
        if state:
            sql += " AND state = ?"
            args.append(state)
        if since:
            sql += " AND fetched_at >= ?"
            args.append(iso(since))
        sql += " ORDER BY fetched_at DESC LIMIT ?"
        args.append(limit)
        return [_decode(r) for r in self.q(sql, tuple(args))]

    def insert_item(self, item: dict) -> bool:
        """Insert a NEW item. Returns False if the id already exists."""
        now = iso()
        row = {k: v for k, v in item.items() if k in ITEM_FIELDS or k == "id"}
        row.setdefault("fetched_at", now)
        row["state"] = State.NEW.value
        row["updated_at"] = now
        row = _encode(row)
        cols = ", ".join(row)
        ph = ", ".join("?" for _ in row)
        with self.tx() as c:
            cur = c.execute(f"INSERT INTO items ({cols}) VALUES ({ph}) ON CONFLICT(id) DO NOTHING", tuple(row.values()))
            if cur.rowcount == 0:
                return False
            c.execute(
                "INSERT INTO decisions (item_id, ts, stage, from_state, to_state, reason)"
                " VALUES (?, ?, 'ingest', NULL, ?, ?)",
                (row["id"], now, State.NEW.value, f"from {row.get('source')}"),
            )
        return True

    def update_fields(self, item_id: str, **fields) -> None:
        bad = set(fields) - ITEM_FIELDS
        if bad or "state" in fields:
            raise ValueError(f"use transition() for state; unknown fields: {bad}")
        fields["updated_at"] = iso()
        enc = _encode(fields)
        sets = ", ".join(f"{k} = ?" for k in enc)
        self.conn.execute(f"UPDATE items SET {sets} WHERE id = ?", (*enc.values(), item_id))

    def transition(
        self,
        item_id: str,
        to: State,
        *,
        stage: str,
        reason: str = "",
        gate: str = "",
        detail: Any = None,
        expect: State | None = None,
        ledger: dict | None = None,
        story: dict | None = None,
        bump_story: str | None = None,
        **fields,
    ) -> bool:
        """Move an item to a new state and record why, atomically.

        ``expect`` makes it a compare-and-set: the move happens only if the item is
        still in that state (used for the publish lock so two workers can never
        release the same item). Returns False if the compare failed.
        """
        now = iso()
        with self.tx() as c:
            row = c.execute("SELECT state FROM items WHERE id = ?", (item_id,)).fetchone()
            if row is None:
                raise KeyError(item_id)
            cur = State(row["state"] if isinstance(row, sqlite3.Row) else row[0])
            if expect is not None and cur != expect:
                return False
            if not check_transition(cur, to):
                raise InvalidTransition(f"{item_id}: {cur.value} -> {to.value} is not allowed")
            fields.update(state=to.value, updated_at=now)
            if to in (State.HELD, State.REJECTED, State.DUPLICATE, State.FAILED) or reason:
                fields.setdefault("reason", reason)
                fields.setdefault("gate", gate)
            enc = _encode(fields)
            sets = ", ".join(f"{k} = ?" for k in enc)
            c.execute(f"UPDATE items SET {sets} WHERE id = ?", (*enc.values(), item_id))
            c.execute(
                "INSERT INTO decisions (item_id, ts, stage, from_state, to_state, gate, reason, detail)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    item_id,
                    now,
                    stage,
                    cur.value,
                    to.value,
                    gate or None,
                    reason or None,
                    json.dumps(detail) if detail is not None else None,
                ),
            )
            if (ledger is not None or story is not None or bump_story) and to != State.PUBLISHED:
                raise InvalidTransition("stories and the ledger are written only on PUBLISHED")
            if story is not None:
                c.execute(
                    f"INSERT INTO stories ({', '.join(story)}) VALUES ({', '.join('?' for _ in story)})",
                    tuple(story.values()),
                )
            if bump_story:
                c.execute("UPDATE stories SET updates = updates + 1 WHERE id = ?", (bump_story,))
            if ledger is not None:
                c.execute(
                    "INSERT INTO ledger (item_id, story_id, kind, ref, adapter, ts) VALUES (?, ?, ?, ?, ?, ?)",
                    (item_id, ledger["story_id"], ledger["kind"], ledger.get("ref"), ledger.get("adapter"), now),
                )
        return True

    def note(self, item_id: str, stage: str, gate: str, reason: str, detail: Any = None) -> None:
        """Record a decision that did not change state (a fix, a pass with remarks)."""
        st = self.one("SELECT state FROM items WHERE id = ?", (item_id,))
        s = st["state"] if st else None
        self.conn.execute(
            "INSERT INTO decisions (item_id, ts, stage, from_state, to_state, gate, reason, detail)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (item_id, iso(), stage, s, s, gate, reason, json.dumps(detail) if detail is not None else None),
        )

    def decisions(self, item_id: str) -> list[dict]:
        return self.q("SELECT * FROM decisions WHERE item_id = ? ORDER BY id", (item_id,))

    def counts(self, since: datetime | None = None) -> dict[str, int]:
        sql, args = "SELECT state, COUNT(*) AS n FROM items", ()
        if since:
            sql += " WHERE fetched_at >= ?"
            args = (iso(since),)
        return {r["state"]: r["n"] for r in self.q(sql + " GROUP BY state", args)}

    # ── seen ────────────────────────────────────────────────────────────────
    def mark_seen(self, source: str, key: str) -> bool:
        cur = self.conn.execute(
            "INSERT INTO seen (source, key, first_seen) VALUES (?, ?, ?) ON CONFLICT DO NOTHING", (source, key, iso())
        )
        return cur.rowcount == 1

    def is_seen(self, source: str, key: str) -> bool:
        return self.one("SELECT 1 AS x FROM seen WHERE source = ? AND key = ?", (source, key)) is not None

    # ── stories / ledger ────────────────────────────────────────────────────
    def story_for_event(self, event_key: str) -> dict | None:
        if not event_key:
            return None
        return self.one("SELECT * FROM stories WHERE event_key = ? ORDER BY published_at LIMIT 1", (event_key,))

    def add_story(self, story: dict) -> None:
        cols = ", ".join(story)
        self.conn.execute(
            f"INSERT INTO stories ({cols}) VALUES ({', '.join('?' for _ in story)})", tuple(story.values())
        )

    def bump_story_updates(self, story_id: str) -> None:
        self.conn.execute("UPDATE stories SET updates = updates + 1 WHERE id = ?", (story_id,))

    def ledger(self, since: datetime | None = None) -> list[dict]:
        if since:
            return self.q("SELECT * FROM ledger WHERE ts >= ? ORDER BY id", (iso(since),))
        return self.q("SELECT * FROM ledger ORDER BY id")

    # ── locks ───────────────────────────────────────────────────────────────
    def acquire_lock(self, key: str, owner: str, ttl_seconds: int) -> bool:
        now = utcnow()
        with self.tx() as c:
            row = c.execute("SELECT owner, expires FROM locks WHERE key = ?", (key,)).fetchone()
            if row is not None:
                exp = parse_iso(row["expires"] if isinstance(row, sqlite3.Row) else row[1])
                holder = row["owner"] if isinstance(row, sqlite3.Row) else row[0]
                if holder != owner and exp and exp > now:
                    return False
                c.execute(
                    "UPDATE locks SET owner = ?, expires = ? WHERE key = ?",
                    (owner, iso(now + timedelta(seconds=ttl_seconds)), key),
                )
            else:
                c.execute(
                    "INSERT INTO locks (key, owner, expires) VALUES (?, ?, ?)",
                    (key, owner, iso(now + timedelta(seconds=ttl_seconds))),
                )
        return True

    def release_lock(self, key: str, owner: str) -> None:
        self.conn.execute("DELETE FROM locks WHERE key = ? AND owner = ?", (key, owner))

    # ── health / heartbeat / alerts / kv ────────────────────────────────────
    def beat(self, stage: str, ok: bool = True, error: str = "") -> None:
        now = iso()
        self.conn.execute(
            "INSERT INTO stage_heartbeat (stage, last_run, last_ok, last_error) VALUES (?, ?, ?, ?)"
            " ON CONFLICT(stage) DO UPDATE SET last_run = excluded.last_run,"
            " last_ok = COALESCE(excluded.last_ok, stage_heartbeat.last_ok),"
            " last_error = excluded.last_error",
            (stage, now, now if ok else None, error or None),
        )

    def source_result(self, source: str, ok: bool, error: str = "", new_items: int = 0) -> None:
        now = iso()
        self.conn.execute("INSERT INTO source_health (source) VALUES (?) ON CONFLICT DO NOTHING", (source,))
        if ok:
            self.conn.execute(
                "UPDATE source_health SET last_ok = ?, consecutive_failures = 0, last_poll = ?,"
                " last_item_at = CASE WHEN ? > 0 THEN ? ELSE last_item_at END WHERE source = ?",
                (now, now, new_items, now, source),
            )
        else:
            self.conn.execute(
                "UPDATE source_health SET last_error = ?, last_error_at = ?, last_poll = ?,"
                " consecutive_failures = consecutive_failures + 1 WHERE source = ?",
                (error[:300], now, now, source),
            )

    def kv_get(self, k: str, default: str | None = None) -> str | None:
        row = self.one("SELECT v FROM kv WHERE k = ?", (k,))
        return row["v"] if row else default

    def kv_set(self, k: str, v: str) -> None:
        self.conn.execute("INSERT INTO kv (k, v) VALUES (?, ?) ON CONFLICT(k) DO UPDATE SET v = excluded.v", (k, v))

    def new_id(self) -> str:
        return uuid.uuid4().hex


def _encode(row: dict) -> dict:
    out = {}
    for k, v in row.items():
        if k in ("tags", "meta") and not isinstance(v, (str, type(None))):
            v = json.dumps(v)
        if isinstance(v, bool):
            v = int(v)
        out[k] = v
    return out


def _decode(row: dict) -> dict:
    for k in ("tags", "meta"):
        v = row.get(k)
        if isinstance(v, str):
            try:
                row[k] = json.loads(v)
            except ValueError:
                pass
    row.setdefault("meta", {})
    if row.get("meta") is None:
        row["meta"] = {}
    if row.get("tags") is None:
        row["tags"] = []
    return row


class _PgConn:  # pragma: no cover - exercised only with a Postgres server
    """Adapts psycopg to the sqlite3 calls Store makes (``?`` placeholders, row dicts)."""

    def __init__(self, conn):
        from psycopg.rows import dict_row

        self._c = conn
        self._c.row_factory = dict_row

    def execute(self, sql: str, args: tuple = ()):
        sql = sql.replace("?", "%s").replace("BEGIN IMMEDIATE", "BEGIN")
        if sql.lstrip().upper().startswith("PRAGMA"):
            return self._c.execute("SELECT 1")
        return self._c.execute(sql, args)
