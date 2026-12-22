"""Chats and messages in SQLite."""

import json
import sqlite3
import threading
import time

from fastapi import HTTPException

from .paths import DB_PATH

_db_lock = threading.Lock()


def db() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


CONN = db()
CONN.executescript(
    """
    CREATE TABLE IF NOT EXISTS sessions (
        id TEXT PRIMARY KEY, title TEXT NOT NULL DEFAULT '', mode TEXT NOT NULL,
        level TEXT NOT NULL, created REAL NOT NULL, updated REAL NOT NULL
    );
    CREATE TABLE IF NOT EXISTS messages (
        id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT NOT NULL,
        kind TEXT NOT NULL, content TEXT NOT NULL, meta TEXT, created REAL NOT NULL
    );
    CREATE INDEX IF NOT EXISTS messages_session ON messages(session_id, id);
    """
)


def q(sql: str, args: tuple = (), one: bool = False):
    with _db_lock:
        cur = CONN.execute(sql, args)
        CONN.commit()
        rows = cur.fetchall()
    rows = [dict(r) for r in rows]
    return (rows[0] if rows else None) if one else rows


def add_message(session_id: str, kind: str, content: str, meta: dict | None = None) -> dict:
    now = time.time()
    with _db_lock:
        cur = CONN.execute(
            "INSERT INTO messages(session_id, kind, content, meta, created) VALUES (?,?,?,?,?)",
            (session_id, kind, content, json.dumps(meta) if meta else None, now),
        )
        CONN.execute("UPDATE sessions SET updated=? WHERE id=?", (now, session_id))
        CONN.commit()
        mid = cur.lastrowid
    return {"id": mid, "kind": kind, "content": content, "meta": meta, "created": now}


def get_session(session_id: str) -> dict:
    s = q("SELECT * FROM sessions WHERE id=?", (session_id,), one=True)
    if not s:
        raise HTTPException(404, "session not found")
    return s


def session_messages(session_id: str) -> list[dict]:
    rows = q("SELECT * FROM messages WHERE session_id=? ORDER BY id", (session_id,))
    for r in rows:
        r["meta"] = json.loads(r["meta"]) if r["meta"] else None
    return rows
