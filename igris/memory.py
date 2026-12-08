"""Memória de longo prazo: fatos sobre o usuário, em SQLite (data/memory.db)."""
from __future__ import annotations

import re
import sqlite3
import threading
import time
import unicodedata

from .paths import DATA

DB = DATA / "memory.db"
_lock = threading.Lock()
_conn: sqlite3.Connection | None = None


def _db() -> sqlite3.Connection:
    global _conn
    if _conn is None:
        _conn = sqlite3.connect(DB, check_same_thread=False)
        _conn.row_factory = sqlite3.Row
        _conn.execute(
            "CREATE TABLE IF NOT EXISTS facts ("
            " id INTEGER PRIMARY KEY, text TEXT NOT NULL,"
            " category TEXT DEFAULT 'geral', created REAL)"
        )
        _conn.commit()
    return _conn


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s.lower())
    return "".join(c for c in s if not unicodedata.combining(c))


def _changed() -> None:
    try:
        from .bus import bus
        bus.memory_changed.emit()
    except Exception:
        pass


def save(text: str, category: str = "geral") -> int:
    text = text.strip()
    with _lock:
        db = _db()
        for row in db.execute("SELECT id, text FROM facts"):
            if _norm(row["text"]) == _norm(text):
                return row["id"]
        cur = db.execute("INSERT INTO facts(text, category, created) VALUES (?,?,?)",
                         (text, category or "geral", time.time()))
        db.commit()
        fid = cur.lastrowid
    _changed()
    return fid  # type: ignore[return-value]


def delete(fact_id: int) -> None:
    with _lock:
        _db().execute("DELETE FROM facts WHERE id=?", (fact_id,))
        _db().commit()
    _changed()


def all_facts() -> list[dict]:
    with _lock:
        rows = _db().execute("SELECT * FROM facts ORDER BY created DESC").fetchall()
    return [dict(r) for r in rows]


def search(query: str, limit: int = 8) -> list[dict]:
    words = [w for w in re.findall(r"\w+", _norm(query)) if len(w) > 2]
    scored = []
    for f in all_facts():
        t = _norm(f["text"] + " " + (f["category"] or ""))
        score = sum(1 for w in words if w in t)
        if score:
            scored.append((score, f))
    scored.sort(key=lambda x: (-x[0], -x[1]["created"]))
    return [f for _, f in scored[:limit]]


def prompt_block(limit: int = 90) -> str:
    facts = all_facts()[:limit]
    if not facts:
        return ""
    lines = "\n".join(f"- {f['text']}" for f in facts)
    return f"[O QUE VOCÊ SABE SOBRE O USUÁRIO]\n{lines}\n"
