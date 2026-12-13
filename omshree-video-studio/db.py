"""SQLite store for 9-stage video projects, landing page orders, and chatbot logs."""

from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

from config import AppConfig

_lock = threading.Lock()

JSON_FIELDS = {
    "outline_json",
    "script_json",
    "storyboard_json",
    "media_manifest_json",
    "proof_report_json",
    "posting_result_json",
    "next_video_ideas_json",
    "revision_log_json",
}

PROJECT_COLUMNS: Dict[str, str] = {
    "slug": "TEXT NOT NULL DEFAULT ''",
    "topic": "TEXT NOT NULL DEFAULT ''",
    "format_key": "TEXT NOT NULL DEFAULT 'detailed'",  # short | detailed
    "language": "TEXT NOT NULL DEFAULT 'hi'",
    "voice_mode": "TEXT NOT NULL DEFAULT 'fast'",  # fast | cloned
    "item_focus": "TEXT DEFAULT ''",
    "origin_context": "TEXT DEFAULT ''",
    "granth_ref": "TEXT DEFAULT ''",
    "cta_url": "TEXT DEFAULT ''",
    "current_stage": "TEXT NOT NULL DEFAULT 'topic_input'",
    "status": "TEXT NOT NULL DEFAULT 'Draft'",  # Draft | Processing | Needs Approval | Approved | Rejected | Posted | Failed
    "progress": "TEXT DEFAULT ''",
    "progress_pct": "INTEGER DEFAULT 0",
    "eta_seconds": "INTEGER DEFAULT 0",
    "render_started_at": "TEXT DEFAULT ''",
    "render_quality": "TEXT DEFAULT 'preview'",
    "revision_count": "INTEGER DEFAULT 0",
    "revision_log_json": "TEXT DEFAULT ''",
    "error": "TEXT DEFAULT ''",
    # Editable stage payloads
    "outline_json": "TEXT DEFAULT ''",
    "next_video_ideas_json": "TEXT DEFAULT ''",
    "script_json": "TEXT DEFAULT ''",
    "storyboard_json": "TEXT DEFAULT ''",
    "media_manifest_json": "TEXT DEFAULT ''",
    # Assembled outputs
    "out_dir": "TEXT DEFAULT ''",
    "video_path": "TEXT DEFAULT ''",
    "thumb_path": "TEXT DEFAULT ''",
    "metadata_text": "TEXT DEFAULT ''",
    # Proofreading & Approval Gate
    "script_approved": "INTEGER DEFAULT 0",
    "audio_approved": "INTEGER DEFAULT 0",
    "visuals_approved": "INTEGER DEFAULT 0",
    "proof_report_json": "TEXT DEFAULT ''",
    "proof_notes": "TEXT DEFAULT ''",
    "approval_decision": "TEXT DEFAULT ''",  # '' | OK | REJECT
    "reviewer_note": "TEXT DEFAULT ''",
    "approved_at": "TEXT DEFAULT ''",
    # Auto-posting
    "privacy": "TEXT DEFAULT 'private'",
    "publish_at": "TEXT DEFAULT ''",
    "posting_result_json": "TEXT DEFAULT ''",
    "posted_at": "TEXT DEFAULT ''",
    "created_at": "TEXT DEFAULT ''",
    "updated_at": "TEXT DEFAULT ''",
}


def now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _db_path() -> Path:
    return AppConfig.from_env().db_path


@contextmanager
def _conn() -> Iterator[sqlite3.Connection]:
    path = _db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=30)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db() -> None:
    cols = ", ".join(f"{k} {v}" for k, v in PROJECT_COLUMNS.items())
    with _lock, _conn() as c:
        c.execute(f"CREATE TABLE IF NOT EXISTS projects (id INTEGER PRIMARY KEY AUTOINCREMENT, {cols})")
        existing = {r["name"] for r in c.execute("PRAGMA table_info(projects)")}
        for k, v in PROJECT_COLUMNS.items():
            if k not in existing:
                c.execute(f"ALTER TABLE projects ADD COLUMN {k} {v}")

        c.execute(
            """
            CREATE TABLE IF NOT EXISTS orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                project_slug TEXT DEFAULT '',
                product_name TEXT NOT NULL,
                customer_name TEXT NOT NULL,
                phone TEXT NOT NULL,
                city TEXT DEFAULT '',
                notes TEXT DEFAULT '',
                status TEXT DEFAULT 'New',
                created_at TEXT DEFAULT ''
            )
            """
        )

        c.execute(
            """
            CREATE TABLE IF NOT EXISTS kaizen_rules (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                category TEXT NOT NULL DEFAULT 'General',
                rule_text TEXT NOT NULL,
                source_project_id INTEGER DEFAULT 0,
                active INTEGER DEFAULT 1,
                applied_count INTEGER DEFAULT 0,
                created_at TEXT DEFAULT ''
            )
            """
        )

        c.execute(
            """
            CREATE TABLE IF NOT EXISTS kaizen_chats (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                project_id INTEGER NOT NULL,
                role TEXT NOT NULL DEFAULT 'user',
                message TEXT NOT NULL,
                category TEXT DEFAULT '',
                created_at TEXT DEFAULT ''
            )
            """
        )


def _deserialize(row: sqlite3.Row) -> Dict[str, Any]:
    d = dict(row)
    for k in JSON_FIELDS:
        raw = d.get(k) or ""
        try:
            d[k] = json.loads(raw) if raw else None
        except json.JSONDecodeError:
            d[k] = None
    return d


def create_project(data: Dict[str, Any]) -> int:
    fields: Dict[str, str] = {}
    for k in PROJECT_COLUMNS:
        if k in data:
            val = data[k]
            if k in JSON_FIELDS and isinstance(val, (dict, list)):
                val = json.dumps(val, ensure_ascii=False)
            fields[k] = "" if val is None else str(val)
    fields.setdefault("status", "Draft")
    fields.setdefault("current_stage", "topic_input")
    fields["created_at"] = fields["updated_at"] = now()
    keys = ", ".join(fields)
    marks = ", ".join("?" for _ in fields)
    with _lock, _conn() as c:
        cur = c.execute(f"INSERT INTO projects ({keys}) VALUES ({marks})", list(fields.values()))
        return int(cur.lastrowid)


def get_project(project_id: int) -> Optional[Dict[str, Any]]:
    with _conn() as c:
        r = c.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
        return _deserialize(r) if r else None


def get_project_by_slug(slug: str) -> Optional[Dict[str, Any]]:
    with _conn() as c:
        r = c.execute("SELECT * FROM projects WHERE slug = ? ORDER BY id DESC LIMIT 1", (slug,)).fetchone()
        return _deserialize(r) if r else None


def list_projects() -> List[Dict[str, Any]]:
    with _conn() as c:
        rows = c.execute("SELECT * FROM projects ORDER BY id DESC").fetchall()
        return [_deserialize(r) for r in rows]


def update_project(project_id: int, **fields: Any) -> None:
    clean: Dict[str, str] = {}
    for k, val in fields.items():
        if k not in PROJECT_COLUMNS:
            continue
        if k in JSON_FIELDS and isinstance(val, (dict, list)):
            val = json.dumps(val, ensure_ascii=False)
        clean[k] = "" if val is None else str(val)
    if not clean:
        return
    clean["updated_at"] = now()
    sets = ", ".join(f"{k} = ?" for k in clean)
    with _lock, _conn() as c:
        c.execute(f"UPDATE projects SET {sets} WHERE id = ?", [*clean.values(), project_id])


def delete_project(project_id: int) -> None:
    with _lock, _conn() as c:
        c.execute("DELETE FROM projects WHERE id = ?", (project_id,))


def create_order(data: Dict[str, Any]) -> int:
    with _lock, _conn() as c:
        cur = c.execute(
            """
            INSERT INTO orders (project_slug, product_name, customer_name, phone, city, notes, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, 'New', ?)
            """,
            (
                data.get("project_slug", ""),
                data.get("product_name", "OM SHREE Certified Item"),
                data.get("customer_name", ""),
                data.get("phone", ""),
                data.get("city", ""),
                data.get("notes", ""),
                now(),
            ),
        )
        return int(cur.lastrowid)


def list_orders() -> List[Dict[str, Any]]:
    with _conn() as c:
        return [dict(r) for r in c.execute("SELECT * FROM orders ORDER BY id DESC").fetchall()]


def add_kaizen_rule(category: str, rule_text: str, source_project_id: int = 0) -> int:
    with _lock, _conn() as c:
        cur = c.execute(
            """
            INSERT INTO kaizen_rules (category, rule_text, source_project_id, active, applied_count, created_at)
            VALUES (?, ?, ?, 1, 0, ?)
            """,
            (category.strip() or "General", rule_text.strip(), int(source_project_id), now()),
        )
        return int(cur.lastrowid)


def list_kaizen_rules(active_only: bool = False) -> List[Dict[str, Any]]:
    q = "SELECT * FROM kaizen_rules WHERE active = 1 ORDER BY id DESC" if active_only else "SELECT * FROM kaizen_rules ORDER BY id DESC"
    with _conn() as c:
        return [dict(r) for r in c.execute(q).fetchall()]


def delete_kaizen_rule(rule_id: int) -> None:
    with _lock, _conn() as c:
        c.execute("DELETE FROM kaizen_rules WHERE id = ?", (rule_id,))


def increment_kaizen_applied(rule_ids: List[int]) -> None:
    if not rule_ids:
        return
    with _lock, _conn() as c:
        for rid in rule_ids:
            c.execute("UPDATE kaizen_rules SET applied_count = applied_count + 1 WHERE id = ?", (rid,))


def add_kaizen_chat(project_id: int, role: str, message: str, category: str = "") -> int:
    with _lock, _conn() as c:
        cur = c.execute(
            """
            INSERT INTO kaizen_chats (project_id, role, message, category, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (int(project_id), role, message.strip(), category, now()),
        )
        return int(cur.lastrowid)


def list_kaizen_chats(project_id: int) -> List[Dict[str, Any]]:
    with _conn() as c:
        rows = c.execute(
            "SELECT * FROM kaizen_chats WHERE project_id = ? ORDER BY id ASC", (int(project_id),)
        ).fetchall()
        return [dict(r) for r in rows]
