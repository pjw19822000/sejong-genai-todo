"""SQLite 기반 To-Do 저장소 (기본 CRUD)."""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime

from . import config

DB_PATH = config.DATA_DIR / "todos.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS todos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    due_date TEXT,
    priority TEXT NOT NULL DEFAULT 'medium',
    category TEXT NOT NULL DEFAULT '기타',
    est_minutes INTEGER,
    reason TEXT,
    source TEXT NOT NULL DEFAULT 'manual',
    done INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ai_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    feature TEXT, prompt_version TEXT, input TEXT, output TEXT,
    ok INTEGER, latency REAL, created_at TEXT
);
"""

FIELDS = ["title", "due_date", "priority", "category", "est_minutes", "reason", "source", "done"]


def _db_path():
    return config.DATA_DIR / "todos.db"


@contextmanager
def conn():
    c = sqlite3.connect(_db_path())
    c.row_factory = sqlite3.Row
    try:
        yield c
        c.commit()
    finally:
        c.close()


def init():
    with conn() as c:
        c.executescript(SCHEMA)


def _row(r):
    d = dict(r)
    d["done"] = bool(d["done"])
    return d


def list_todos(include_done: bool = True):
    q = "SELECT * FROM todos"
    if not include_done:
        q += " WHERE done = 0"
    q += """ ORDER BY done ASC,
             CASE priority WHEN 'high' THEN 0 WHEN 'medium' THEN 1 ELSE 2 END,
             COALESCE(due_date, '9999-12-31'), id"""
    with conn() as c:
        return [_row(r) for r in c.execute(q)]


def get(todo_id: int):
    with conn() as c:
        r = c.execute("SELECT * FROM todos WHERE id=?", (todo_id,)).fetchone()
        return _row(r) if r else None


def create(item: dict) -> dict:
    data = {k: item.get(k) for k in FIELDS}
    data["priority"] = data["priority"] or "medium"
    data["category"] = data["category"] or "기타"
    data["source"] = data["source"] or "manual"
    data["done"] = int(bool(data["done"]))
    with conn() as c:
        cur = c.execute(
            f"INSERT INTO todos ({', '.join(FIELDS)}, created_at) VALUES ({', '.join('?' * len(FIELDS))}, ?)",
            [data[k] for k in FIELDS] + [datetime.now().isoformat(timespec="seconds")],
        )
        new_id = cur.lastrowid
    return get(new_id)


def update(todo_id: int, patch: dict):
    patch = {k: v for k, v in patch.items() if k in FIELDS and v is not None}
    if "done" in patch:
        patch["done"] = int(bool(patch["done"]))
    if patch:
        with conn() as c:
            c.execute(f"UPDATE todos SET {', '.join(f'{k}=?' for k in patch)} WHERE id=?",
                      list(patch.values()) + [todo_id])
    return get(todo_id)


def delete(todo_id: int) -> bool:
    with conn() as c:
        return c.execute("DELETE FROM todos WHERE id=?", (todo_id,)).rowcount > 0


def log_ai(feature, prompt_version, input_text, output_text, ok, latency):
    with conn() as c:
        c.execute("INSERT INTO ai_logs (feature, prompt_version, input, output, ok, latency, created_at) VALUES (?,?,?,?,?,?,?)",
                  (feature, prompt_version, input_text, output_text, int(ok), latency,
                   datetime.now().isoformat(timespec="seconds")))
