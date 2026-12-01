"""SQLite persistence and safe read-only querying for DevTrack MCP Server."""

from __future__ import annotations

import os
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

VALID_STATUSES = ("saved", "applied", "oa", "interview", "offer", "rejected")
VALID_DIFFICULTIES = ("easy", "medium", "hard")
VALID_DSA_STATUSES = ("todo", "attempted", "solved")
_FORBIDDEN_SQL_PATTERN = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|CREATE|REPLACE|TRUNCATE|ATTACH|DETACH|PRAGMA|VACUUM|REINDEX)\b",
    re.IGNORECASE,
)


def get_default_db_path() -> Path:
    """Return the configured SQLite database path."""
    env_path = os.getenv("DEVTRACK_DB_PATH")
    if env_path:
        return Path(env_path)
    return Path(__file__).resolve().parent.parent / "data" / "devtrack.db"


def _connect(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn


def init_db(db_path: Path) -> None:
    """Create tracker tables if they do not already exist."""
    with _connect(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS applications (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                company TEXT NOT NULL,
                role TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'applied',
                url TEXT NOT NULL DEFAULT '',
                notes TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS dsa_problems (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                platform TEXT NOT NULL DEFAULT 'LeetCode',
                topic TEXT NOT NULL,
                difficulty TEXT NOT NULL DEFAULT 'medium',
                status TEXT NOT NULL DEFAULT 'solved',
                url TEXT NOT NULL DEFAULT '',
                notes TEXT NOT NULL DEFAULT '',
                needs_revision INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        conn.commit()


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def add_application(
    db_path: Path,
    company: str,
    role: str,
    status: str = "applied",
    url: str = "",
    notes: str = "",
) -> dict[str, Any]:
    """Insert a new job application record and return the created row."""
    normalized_status = status.strip().lower()
    if normalized_status not in VALID_STATUSES:
        raise ValueError(
            f"Invalid status '{status}'. Allowed values: {', '.join(VALID_STATUSES)}"
        )
    company_clean = company.strip()
    role_clean = role.strip()
    if not company_clean or not role_clean:
        raise ValueError("Both 'company' and 'role' must be non-empty.")

    init_db(db_path)
    now = _utc_now()
    with _connect(db_path) as conn:
        cursor = conn.execute(
            """
            INSERT INTO applications (company, role, status, url, notes, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (company_clean, role_clean, normalized_status, url.strip(), notes.strip(), now, now),
        )
        conn.commit()
        row = conn.execute(
            "SELECT * FROM applications WHERE id = ?", (cursor.lastrowid,)
        ).fetchone()
    return dict(row)


def update_application(
    db_path: Path,
    app_id: int,
    status: str,
    notes: str | None = None,
) -> dict[str, Any]:
    """Update an existing application's status and optionally its notes."""
    normalized_status = status.strip().lower()
    if normalized_status not in VALID_STATUSES:
        raise ValueError(
            f"Invalid status '{status}'. Allowed values: {', '.join(VALID_STATUSES)}"
        )

    init_db(db_path)
    now = _utc_now()
    with _connect(db_path) as conn:
        existing = conn.execute(
            "SELECT * FROM applications WHERE id = ?", (app_id,)
        ).fetchone()
        if existing is None:
            raise LookupError(f"No job application found with id={app_id}.")

        new_notes = existing["notes"] if notes is None else notes.strip()
        conn.execute(
            """
            UPDATE applications
            SET status = ?, notes = ?, updated_at = ?
            WHERE id = ?
            """,
            (normalized_status, new_notes, now, app_id),
        )
        conn.commit()
        updated = conn.execute(
            "SELECT * FROM applications WHERE id = ?", (app_id,)
        ).fetchone()
    return dict(updated)


def list_applications(
    db_path: Path,
    status: str = "",
    limit: int = 25,
) -> list[dict[str, Any]]:
    """List tracked job applications, optionally filtered by status."""
    init_db(db_path)
    safe_limit = max(1, min(limit, 100))
    status_clean = status.strip().lower()

    with _connect(db_path) as conn:
        if status_clean:
            if status_clean not in VALID_STATUSES:
                raise ValueError(
                    f"Invalid status '{status}'. Allowed values: {', '.join(VALID_STATUSES)}"
                )
            rows = conn.execute(
                """
                SELECT * FROM applications
                WHERE status = ?
                ORDER BY updated_at DESC, id DESC
                LIMIT ?
                """,
                (status_clean, safe_limit),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT * FROM applications
                ORDER BY updated_at DESC, id DESC
                LIMIT ?
                """,
                (safe_limit,),
            ).fetchall()
    return [dict(r) for r in rows]


def get_summary(db_path: Path) -> dict[str, Any]:
    """Return total counts grouped by application status and DSA progress."""
    init_db(db_path)
    with _connect(db_path) as conn:
        total = conn.execute("SELECT COUNT(*) AS c FROM applications").fetchone()["c"]
        counts = conn.execute(
            "SELECT status, COUNT(*) AS count FROM applications GROUP BY status ORDER BY count DESC"
        ).fetchall()
        dsa_total = conn.execute("SELECT COUNT(*) AS c FROM dsa_problems").fetchone()["c"]
        dsa_rev = conn.execute(
            "SELECT COUNT(*) AS c FROM dsa_problems WHERE needs_revision = 1"
        ).fetchone()["c"]
        dsa_diff = conn.execute(
            "SELECT difficulty, COUNT(*) AS count FROM dsa_problems GROUP BY difficulty ORDER BY count DESC"
        ).fetchall()
    return {
        "total": total,
        "by_status": {row["status"]: row["count"] for row in counts},
        "dsa_total": dsa_total,
        "dsa_needs_revision": dsa_rev,
        "dsa_by_difficulty": {row["difficulty"]: row["count"] for row in dsa_diff},
        "db_path": str(db_path),
    }


def log_dsa_problem(
    db_path: Path,
    title: str,
    topic: str,
    difficulty: str = "medium",
    status: str = "solved",
    platform: str = "LeetCode",
    url: str = "",
    notes: str = "",
    needs_revision: bool = False,
) -> dict[str, Any]:
    """Insert a DSA or interview prep problem into the dsa_problems table."""
    title_clean = title.strip()
    topic_clean = topic.strip()
    if not title_clean or not topic_clean:
        raise ValueError("Both 'title' and 'topic' must be non-empty.")

    diff_norm = difficulty.strip().lower()
    if diff_norm not in VALID_DIFFICULTIES:
        raise ValueError(
            f"Invalid difficulty '{difficulty}'. Allowed values: {', '.join(VALID_DIFFICULTIES)}"
        )

    status_norm = status.strip().lower()
    if status_norm not in VALID_DSA_STATUSES:
        raise ValueError(
            f"Invalid DSA status '{status}'. Allowed values: {', '.join(VALID_DSA_STATUSES)}"
        )

    init_db(db_path)
    now = _utc_now()
    with _connect(db_path) as conn:
        cursor = conn.execute(
            """
            INSERT INTO dsa_problems (
                title, platform, topic, difficulty, status, url, notes, needs_revision, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                title_clean,
                platform.strip() or "LeetCode",
                topic_clean,
                diff_norm,
                status_norm,
                url.strip(),
                notes.strip(),
                1 if needs_revision else 0,
                now,
                now,
            ),
        )
        conn.commit()
        row = conn.execute(
            "SELECT * FROM dsa_problems WHERE id = ?", (cursor.lastrowid,)
        ).fetchone()
    result = dict(row)
    result["needs_revision"] = bool(result["needs_revision"])
    return result


def list_dsa_problems(
    db_path: Path,
    topic: str = "",
    difficulty: str = "",
    needs_revision_only: bool = False,
    limit: int = 25,
) -> list[dict[str, Any]]:
    """List DSA problems filtered by optional topic, difficulty, or revision flag."""
    init_db(db_path)
    safe_limit = max(1, min(limit, 100))

    clauses: list[str] = []
    params: list[Any] = []

    if topic.strip():
        clauses.append("LOWER(topic) LIKE ?")
        params.append(f"%{topic.strip().lower()}%")
    if difficulty.strip():
        diff_norm = difficulty.strip().lower()
        if diff_norm not in VALID_DIFFICULTIES:
            raise ValueError(
                f"Invalid difficulty '{difficulty}'. Allowed values: {', '.join(VALID_DIFFICULTIES)}"
            )
        clauses.append("difficulty = ?")
        params.append(diff_norm)
    if needs_revision_only:
        clauses.append("needs_revision = 1")

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    params.append(safe_limit)

    with _connect(db_path) as conn:
        rows = conn.execute(
            f"""
            SELECT * FROM dsa_problems
            {where_sql}
            ORDER BY updated_at DESC, id DESC
            LIMIT ?
            """,
            params,
        ).fetchall()

    results = []
    for r in rows:
        item = dict(r)
        item["needs_revision"] = bool(item["needs_revision"])
        results.append(item)
    return results


def run_readonly_query(db_path: Path, sql: str, max_rows: int = 50) -> list[dict[str, Any]]:
    """Execute a validated read-only SELECT/WITH query against the tracker DB."""
    cleaned = sql.strip().rstrip(";").strip()
    if not cleaned:
        raise ValueError("SQL query cannot be empty.")
    if ";" in cleaned:
        raise ValueError("Multiple SQL statements are not allowed.")

    upper_start = cleaned.lstrip("(").upper()
    if not (upper_start.startswith("SELECT") or upper_start.startswith("WITH")):
        raise ValueError("Only read-only SELECT or WITH queries are permitted.")
    if _FORBIDDEN_SQL_PATTERN.search(cleaned):
        raise ValueError("Query contains disallowed write or DDL keywords.")

    init_db(db_path)
    safe_limit = max(1, min(max_rows, 200))
    ro_uri = f"file:{db_path.resolve().as_posix()}?mode=ro"
    conn = sqlite3.connect(ro_uri, uri=True)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(cleaned).fetchmany(safe_limit)
        return [dict(r) for r in rows]
    finally:
        conn.close()
