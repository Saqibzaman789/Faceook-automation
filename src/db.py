"""SQLite helpers. One table ``posts`` records every generation + publish."""
from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Iterable

ROOT = Path(os.getenv("FB_APP_ROOT") or Path(__file__).resolve().parent.parent)
DB_PATH = ROOT / "data" / "posts.db"


def set_db_path(path: str | Path) -> None:
    """Point the DB at a per-site file (called with ``cfg.database_path``)."""
    global DB_PATH
    DB_PATH = Path(path)

SCHEMA = """
CREATE TABLE IF NOT EXISTS posts (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    post_date     TEXT NOT NULL,
    pillar        TEXT,
    topic         TEXT NOT NULL,
    title         TEXT,
    hook          TEXT,
    image_prompt  TEXT,
    caption       TEXT,
    hashtags      TEXT,
    alt_text      TEXT,
    image_path    TEXT,
    first_comment TEXT,
    status        TEXT NOT NULL DEFAULT 'draft',
    fb_post_id    TEXT,
    scheduled_ts  INTEGER,
    error         TEXT,
    created_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_posts_topic ON posts(topic);
CREATE INDEX IF NOT EXISTS idx_posts_status ON posts(status);
"""


def _connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with _connect() as conn:
        conn.executescript(SCHEMA)
        _migrate(conn)


def _migrate(conn: sqlite3.Connection) -> None:
    """Add columns introduced after a DB was first created (safe to re-run)."""
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(posts)")}
    if "first_comment" not in cols:
        conn.execute("ALTER TABLE posts ADD COLUMN first_comment TEXT")


def insert_post(
    *,
    post_date: str,
    topic: str,
    pillar: str | None = None,
    title: str | None = None,
    hook: str | None = None,
    image_prompt: str | None = None,
    caption: str | None = None,
    hashtags: Iterable[str] | None = None,
    alt_text: str | None = None,
    image_path: str | None = None,
    first_comment: str | None = None,
    status: str = "draft",
    scheduled_ts: int | None = None,
) -> int:
    init_db()
    with _connect() as conn:
        cur = conn.execute(
            """
            INSERT INTO posts (post_date, pillar, topic, title, hook, image_prompt,
                               caption, hashtags, alt_text, image_path, first_comment,
                               status, scheduled_ts, created_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                post_date,
                pillar,
                topic,
                title,
                hook,
                image_prompt,
                caption,
                json.dumps(list(hashtags or [])),
                alt_text,
                image_path,
                first_comment,
                status,
                scheduled_ts,
                datetime.now().isoformat(timespec="seconds"),
            ),
        )
        return int(cur.lastrowid)


def update_post(post_id: int, **fields: Any) -> None:
    if not fields:
        return
    allowed = {
        "status",
        "fb_post_id",
        "error",
        "image_path",
        "scheduled_ts",
    }
    sets = {k: v for k, v in fields.items() if k in allowed}
    if not sets:
        return
    cols = ", ".join(f"{k}=?" for k in sets)
    with _connect() as conn:
        conn.execute(
            f"UPDATE posts SET {cols} WHERE id=?", (*sets.values(), post_id)
        )


def get_post(post_id: int) -> dict | None:
    init_db()
    with _connect() as conn:
        row = conn.execute("SELECT * FROM posts WHERE id=?", (post_id,)).fetchone()
    return _row_to_dict(row) if row else None


def _recent_where(since_days: int | None, extra: str = "") -> tuple[str, tuple]:
    """Build the WHERE clause for the duplicate-protection history window."""
    parts = [extra] if extra else []
    params: tuple = ()
    if since_days and since_days > 0:
        cutoff = (datetime.now() - timedelta(days=int(since_days))).date().isoformat()
        parts.append("post_date >= ?")
        params = (cutoff,)
    return (" WHERE " + " AND ".join(parts) if parts else ""), params


def recent_topics(limit: int = 30, since_days: int | None = None) -> list[str]:
    """Topics from recent posts, newest first (used to avoid repeats)."""
    init_db()
    where, params = _recent_where(since_days)
    with _connect() as conn:
        rows = conn.execute(
            f"SELECT topic FROM posts{where} ORDER BY id DESC LIMIT ?", (*params, limit)
        ).fetchall()
    return [r["topic"] for r in rows if r["topic"]]


def recent_titles(limit: int = 30, since_days: int | None = None) -> list[str]:
    """Card titles from recent posts (used to keep every title unique)."""
    init_db()
    where, params = _recent_where(
        since_days, "title IS NOT NULL AND title != ''"
    )
    with _connect() as conn:
        rows = conn.execute(
            f"SELECT title FROM posts{where} ORDER BY id DESC LIMIT ?", (*params, limit)
        ).fetchall()
    return [r["title"] for r in rows]


def recent_captions(limit: int = 30, since_days: int | None = None) -> list[str]:
    """Captions from recent posts (used to keep every caption fresh)."""
    init_db()
    where, params = _recent_where(
        since_days, "caption IS NOT NULL AND caption != ''"
    )
    with _connect() as conn:
        rows = conn.execute(
            f"SELECT caption FROM posts{where} ORDER BY id DESC LIMIT ?", (*params, limit)
        ).fetchall()
    return [r["caption"] for r in rows]


def delete_post(post_id: int) -> int:
    """Delete one history row (does not delete anything on Facebook)."""
    init_db()
    with _connect() as conn:
        return conn.execute("DELETE FROM posts WHERE id=?", (post_id,)).rowcount


def list_posts(limit: int = 20) -> list[dict]:
    init_db()
    with _connect() as conn:
        rows = conn.execute(
            "SELECT * FROM posts ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
    return [_row_to_dict(r) for r in rows]


def scheduled_timestamps() -> set[int]:
    """All non-null scheduled timestamps already stored (for idempotent scheduling)."""
    init_db()
    with _connect() as conn:
        rows = conn.execute(
            "SELECT scheduled_ts FROM posts WHERE scheduled_ts IS NOT NULL"
        ).fetchall()
    return {int(r["scheduled_ts"]) for r in rows}


def scheduled_fb_ids() -> set[str]:
    """Normalised Graph post ids of posts *we* scheduled (status='scheduled')."""
    init_db()
    with _connect() as conn:
        rows = conn.execute(
            "SELECT fb_post_id FROM posts "
            "WHERE status='scheduled' AND fb_post_id IS NOT NULL"
        ).fetchall()
    return {_norm_pid(r["fb_post_id"]) for r in rows if r["fb_post_id"]}


def _norm_pid(pid: str | None) -> str:
    """Post ids appear both as 'PAGEID_POSTID' and bare 'POSTID'; normalise."""
    return str(pid or "").split("_")[-1]


def delete_by_fb_ids(fb_ids: list[str]) -> int:
    """Remove rows for the given Graph post ids (used when we cancel them on FB)."""
    ids = {_norm_pid(i) for i in fb_ids if i}
    if not ids:
        return 0
    init_db()
    with _connect() as conn:
        removed = 0
        for row in conn.execute("SELECT id, fb_post_id FROM posts").fetchall():
            if _norm_pid(row["fb_post_id"]) in ids:
                conn.execute("DELETE FROM posts WHERE id=?", (row["id"],))
                removed += 1
        return removed


def reconcile_scheduled(fb_ids: list[str]) -> int:
    """Reset rows still marked 'scheduled' that are no longer on Facebook.

    Returns how many rows were cleared back to 'draft'.
    """
    live = {_norm_pid(i) for i in fb_ids if i}
    init_db()
    with _connect() as conn:
        rows = conn.execute(
            "SELECT id, fb_post_id FROM posts WHERE scheduled_ts IS NOT NULL"
        ).fetchall()
        stale = [r["id"] for r in rows if _norm_pid(r["fb_post_id"]) not in live]
        if stale:
            conn.executemany(
                "UPDATE posts SET status='draft', scheduled_ts=NULL WHERE id=?",
                [(i,) for i in stale],
            )
        return len(stale)


def _row_to_dict(row: sqlite3.Row) -> dict:
    d = dict(row)
    try:
        d["hashtags"] = json.loads(d.get("hashtags") or "[]")
    except Exception:
        d["hashtags"] = []
    return d
