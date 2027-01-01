"""
NEXUS SQLite Persistence Layer.

Stores automation batches (including execution time) and per-file history
records inside database/nexus.db using Python's built-in sqlite3 module.
"""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

APP_ROOT = Path(__file__).resolve().parent
DB_DIR = APP_ROOT / "database"
DB_PATH = DB_DIR / "nexus.db"


@contextmanager
def get_connection() -> Iterator[sqlite3.Connection]:
    """Yield a SQLite connection with Row access and close it cleanly on exit."""
    DB_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    try:
        yield conn
    finally:
        conn.close()


def init_db() -> None:
    """Initialize required SQLite tables, indexes, and lightweight migrations."""
    with get_connection() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS automation_batches (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                batch_code TEXT UNIQUE NOT NULL,
                folder_name TEXT NOT NULL,
                folder_path TEXT NOT NULL,
                total_scanned INTEGER NOT NULL DEFAULT 0,
                organized_count INTEGER NOT NULL DEFAULT 0,
                skipped_count INTEGER NOT NULL DEFAULT 0,
                failed_count INTEGER NOT NULL DEFAULT 0,
                execution_time_ms REAL NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            );
            """
        )
        # Safe migration for existing databases created before execution_time_ms
        cols = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(automation_batches);").fetchall()
        }
        if "execution_time_ms" not in cols:
            conn.execute(
                "ALTER TABLE automation_batches ADD COLUMN execution_time_ms REAL NOT NULL DEFAULT 0;"
            )

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS automation_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                batch_id INTEGER,
                filename TEXT NOT NULL,
                final_filename TEXT,
                original_location TEXT NOT NULL,
                destination_location TEXT,
                category TEXT NOT NULL,
                status TEXT NOT NULL,
                notes TEXT,
                timestamp TEXT NOT NULL,
                FOREIGN KEY (batch_id) REFERENCES automation_batches(id) ON DELETE SET NULL
            );
            """
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_history_timestamp ON automation_history(timestamp DESC);"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_history_category ON automation_history(category);"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_history_status ON automation_history(status);"
        )
        conn.commit()


def record_batch(summary: dict[str, Any]) -> int:
    """Persist a completed organization batch and all file operation records."""
    init_db()
    with get_connection() as conn:
        cursor = conn.execute(
            """
            INSERT INTO automation_batches (
                batch_code, folder_name, folder_path,
                total_scanned, organized_count, skipped_count, failed_count,
                execution_time_ms, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                summary["batch_code"],
                summary["folder_name"],
                summary["folder_path"],
                summary["total_scanned"],
                summary["organized_count"],
                summary["skipped_count"],
                summary["failed_count"],
                float(summary.get("execution_time_ms", 0.0)),
                summary["created_at"],
            ),
        )
        batch_id = int(cursor.lastrowid)

        rows = [
            (
                batch_id,
                rec["filename"],
                rec.get("final_filename", ""),
                rec["original_location"],
                rec.get("destination_location", ""),
                rec["category"],
                rec["status"],
                rec.get("notes", ""),
                rec["timestamp"],
            )
            for rec in summary.get("records", [])
        ]
        if rows:
            conn.executemany(
                """
                INSERT INTO automation_history (
                    batch_id, filename, final_filename, original_location,
                    destination_location, category, status, notes, timestamp
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                rows,
            )
        conn.commit()
    return batch_id


def get_history(
    search: str = "",
    category: str = "",
    status: str = "",
    limit: int = 300,
) -> list[dict[str, Any]]:
    """Query automation history with optional search, category, and status filters."""
    init_db()
    conditions: list[str] = []
    params: list[Any] = []

    if search and search.strip():
        like = f"%{search.strip()}%"
        conditions.append(
            "(h.filename LIKE ? OR h.final_filename LIKE ? OR h.original_location LIKE ? OR h.destination_location LIKE ? OR h.notes LIKE ?)"
        )
        params.extend([like, like, like, like, like])

    if category and category.strip() and category.lower() != "all":
        conditions.append("h.category = ?")
        params.append(category.strip())

    if status and status.strip() and status.lower() != "all":
        conditions.append("h.status = ?")
        params.append(status.strip())

    where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    safe_limit = max(1, min(int(limit), 2000))
    params.append(safe_limit)

    query = f"""
        SELECT h.id, h.batch_id, h.filename, h.final_filename, h.original_location,
               h.destination_location, h.category, h.status, h.notes, h.timestamp,
               COALESCE(b.execution_time_ms, 0) AS execution_time_ms
        FROM automation_history h
        LEFT JOIN automation_batches b ON b.id = h.batch_id
        {where_clause}
        ORDER BY h.id DESC
        LIMIT ?
    """
    with get_connection() as conn:
        rows = conn.execute(query, params).fetchall()
    return [dict(row) for row in rows]


def get_records_for_report(batch_id: int | None = None) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Fetch history rows and aggregate summary metrics for CSV export."""
    init_db()
    with get_connection() as conn:
        if batch_id is not None:
            rows = conn.execute(
                """
                SELECT h.filename, h.final_filename, h.original_location,
                       h.destination_location, h.category, h.status, h.notes, h.timestamp,
                       COALESCE(b.execution_time_ms, 0) AS execution_time_ms
                FROM automation_history h
                LEFT JOIN automation_batches b ON b.id = h.batch_id
                WHERE h.batch_id = ?
                ORDER BY h.id ASC
                """,
                (int(batch_id),),
            ).fetchall()
            meta_row = conn.execute(
                """
                SELECT total_scanned, organized_count, skipped_count, failed_count,
                       execution_time_ms, created_at, folder_name
                FROM automation_batches
                WHERE id = ?
                """,
                (int(batch_id),),
            ).fetchone()
            cat_rows = conn.execute(
                """
                SELECT category, COUNT(*) AS count
                FROM automation_history
                WHERE batch_id = ?
                GROUP BY category
                ORDER BY count DESC
                """,
                (int(batch_id),),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT h.filename, h.final_filename, h.original_location,
                       h.destination_location, h.category, h.status, h.notes, h.timestamp,
                       COALESCE(b.execution_time_ms, 0) AS execution_time_ms
                FROM automation_history h
                LEFT JOIN automation_batches b ON b.id = h.batch_id
                ORDER BY h.id DESC
                """
            ).fetchall()
            meta_row = conn.execute(
                """
                SELECT
                    COALESCE(SUM(total_scanned), 0) AS total_scanned,
                    COALESCE(SUM(organized_count), 0) AS organized_count,
                    COALESCE(SUM(skipped_count), 0) AS skipped_count,
                    COALESCE(SUM(failed_count), 0) AS failed_count,
                    COALESCE(SUM(execution_time_ms), 0) AS execution_time_ms,
                    MAX(created_at) AS created_at,
                    'All Organized Folders' AS folder_name
                FROM automation_batches
                """
            ).fetchone()
            cat_rows = conn.execute(
                """
                SELECT category, COUNT(*) AS count
                FROM automation_history
                GROUP BY category
                ORDER BY count DESC
                """
            ).fetchall()

    summary = {
        "folder_name": meta_row["folder_name"] if meta_row and meta_row["folder_name"] else "—",
        "total_scanned": int(meta_row["total_scanned"]) if meta_row else 0,
        "organized_count": int(meta_row["organized_count"]) if meta_row else 0,
        "skipped_count": int(meta_row["skipped_count"]) if meta_row else 0,
        "failed_count": int(meta_row["failed_count"]) if meta_row else 0,
        "execution_time_ms": round(float(meta_row["execution_time_ms"]), 2) if meta_row else 0.0,
        "generated_at": meta_row["created_at"] if meta_row and meta_row["created_at"] else "—",
        "categories": {row["category"]: int(row["count"]) for row in cat_rows},
    }
    return [dict(row) for row in rows], summary


def get_stats() -> dict[str, Any]:
    """Compute overall automation statistics for the UI and NEXUS assistant."""
    init_db()
    with get_connection() as conn:
        batch_row = conn.execute(
            """
            SELECT
                COUNT(*) AS total_batches,
                COALESCE(SUM(total_scanned), 0) AS total_scanned,
                COALESCE(SUM(organized_count), 0) AS total_organized,
                COALESCE(SUM(skipped_count), 0) AS total_skipped,
                COALESCE(SUM(failed_count), 0) AS total_failed,
                COALESCE(SUM(execution_time_ms), 0) AS total_execution_time_ms,
                MAX(created_at) AS last_run
            FROM automation_batches
            """
        ).fetchone()

        cat_rows = conn.execute(
            """
            SELECT category, COUNT(*) AS count
            FROM automation_history
            WHERE status = 'Organized'
            GROUP BY category
            ORDER BY count DESC
            """
        ).fetchall()

    return {
        "total_batches": int(batch_row["total_batches"]) if batch_row else 0,
        "total_scanned": int(batch_row["total_scanned"]) if batch_row else 0,
        "total_organized": int(batch_row["total_organized"]) if batch_row else 0,
        "total_skipped": int(batch_row["total_skipped"]) if batch_row else 0,
        "total_failed": int(batch_row["total_failed"]) if batch_row else 0,
        "total_execution_time_ms": round(float(batch_row["total_execution_time_ms"]), 2)
        if batch_row
        else 0.0,
        "last_run": batch_row["last_run"] if batch_row and batch_row["last_run"] else None,
        "category_breakdown": {row["category"]: int(row["count"]) for row in cat_rows},
    }


def get_batch_summary(batch_id: int) -> dict[str, Any] | None:
    """Return a single batch summary by ID, or None if not found."""
    init_db()
    with get_connection() as conn:
        row = conn.execute(
            """
            SELECT id, batch_code, folder_name, folder_path,
                   total_scanned, organized_count, skipped_count, failed_count,
                   execution_time_ms, created_at
            FROM automation_batches
            WHERE id = ?
            """,
            (int(batch_id),),
        ).fetchone()
    return dict(row) if row else None
