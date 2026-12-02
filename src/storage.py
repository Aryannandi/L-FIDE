"""Lightweight local SQLite persistence for L-FDIE examination records.

Stores reproducible examination payloads and human-authored examiner notes
locally without requiring external databases or cloud services.
"""

from __future__ import annotations
# MODULE LOG: src/storage.py — traced functions log ENTER/EXIT/ERROR via log_call(LOG).
from src.observability import get_logger, log_call

LOG = get_logger(__name__)

import logging

logger = logging.getLogger(__name__)


import json
import sqlite3
from pathlib import Path
from typing import Any

from src.config import EXAMINATIONS_DB_PATH


_SCHEMA = """
CREATE TABLE IF NOT EXISTS examinations (
    examination_id TEXT PRIMARY KEY,
    timestamp_utc TEXT NOT NULL,
    filename TEXT NOT NULL,
    file_type TEXT,
    format TEXT,
    sha256 TEXT,
    size_bytes INTEGER,
    software_version TEXT,
    examiner_notes TEXT NOT NULL DEFAULT '',
    payload_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_examinations_timestamp ON examinations (timestamp_utc DESC);
CREATE INDEX IF NOT EXISTS idx_examinations_sha256 ON examinations (sha256);
"""


# TRACE: Internal helper: connect — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _connect(db_path: Path | None = None) -> sqlite3.Connection:
    """Internal helper: connect. Logs entry, exit, duration, and errors."""
    target = Path(db_path or EXAMINATIONS_DB_PATH)
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(target), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


# TRACE: Init db — entry, exit, duration, and errors are logged.
@log_call(LOG)
def init_db(db_path: Path | None = None) -> None:
    """Init db. Logs entry, exit, duration, and errors."""
    conn = _connect(db_path)
    try:
        conn.executescript(_SCHEMA)
        conn.commit()
    finally:
        conn.close()


# TRACE: Save examination — entry, exit, duration, and errors are logged.
@log_call(LOG)
def save_examination(
    payload: dict[str, Any],
    examiner_notes: str = "",
    db_path: Path | None = None,
) -> str | None:
    """Persist an /analyze payload and return its examination_id."""

    result = payload.get("result") if isinstance(payload.get("result"), dict) else payload
    if not isinstance(result, dict):
        logger.warning("save_examination skipped; payload has no result dict")
        return None
    record = result.get("examination_record") or {}
    exam_id = record.get("examination_id")
    if not exam_id:
        logger.warning("save_examination skipped; missing examination_id")
        return None

    init_db(db_path)
    conn = _connect(db_path)
    try:
        conn.execute(
            """
            INSERT INTO examinations (
                examination_id, timestamp_utc, filename, file_type, format,
                sha256, size_bytes, software_version, examiner_notes, payload_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(examination_id) DO UPDATE SET
                payload_json = excluded.payload_json
            """,
            (
                str(exam_id),
                str(record.get("timestamp_utc") or ""),
                str(payload.get("filename") or record.get("original_filename") or "unknown"),
                str(result.get("file_type") or ""),
                str(result.get("format") or record.get("detected_format") or ""),
                str(record.get("sha256") or ""),
                int(payload.get("size_bytes") or record.get("size_bytes") or 0),
                str(record.get("software_version") or ""),
                str(examiner_notes or ""),
                json.dumps(payload),
            ),
        )
        conn.commit()
    except sqlite3.Error:
        logger.error("failed to persist examination; id=%s", exam_id)
        raise
    finally:
        conn.close()

    logger.info("saved examination; id=%s", exam_id)
    return str(exam_id)


# TRACE: List examinations — entry, exit, duration, and errors are logged.
@log_call(LOG)
def list_examinations(
    limit: int = 50,
    query: str | None = None,
    db_path: Path | None = None,
) -> list[dict[str, Any]]:
    """List examinations. Logs entry, exit, duration, and errors."""
    init_db(db_path)
    conn = _connect(db_path)
    try:
        safe_limit = max(1, min(200, int(limit)))
        if query and query.strip():
            q = f"%{query.strip()}%"
            rows = conn.execute(
                """
                SELECT examination_id, timestamp_utc, filename, file_type, format,
                       sha256, size_bytes, software_version, examiner_notes
                FROM examinations
                WHERE filename LIKE ? OR sha256 LIKE ? OR examination_id LIKE ?
                ORDER BY timestamp_utc DESC
                LIMIT ?
                """,
                (q, q, q, safe_limit),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT examination_id, timestamp_utc, filename, file_type, format,
                       sha256, size_bytes, software_version, examiner_notes
                FROM examinations
                ORDER BY timestamp_utc DESC
                LIMIT ?
                """,
                (safe_limit,),
            ).fetchall()

        return [
            {
                "examination_id": r["examination_id"],
                "timestamp_utc": r["timestamp_utc"],
                "filename": r["filename"],
                "file_type": r["file_type"],
                "format": r["format"],
                "sha256": r["sha256"],
                "size_bytes": r["size_bytes"],
                "software_version": r["software_version"],
                "has_notes": bool((r["examiner_notes"] or "").strip()),
            }
            for r in rows
        ]
    finally:
        conn.close()


# TRACE: Get examination — entry, exit, duration, and errors are logged.
@log_call(LOG)
def get_examination(
    examination_id: str,
    db_path: Path | None = None,
) -> dict[str, Any] | None:
    """Get examination. Logs entry, exit, duration, and errors."""
    init_db(db_path)
    conn = _connect(db_path)
    try:
        row = conn.execute(
            "SELECT payload_json, examiner_notes FROM examinations WHERE examination_id = ?",
            (examination_id,),
        ).fetchone()
        if not row:
            return None
        return {
            "examination_id": examination_id,
            "examiner_notes": row["examiner_notes"],
            "payload": json.loads(row["payload_json"]),
        }
    finally:
        conn.close()


# TRACE: Update examiner notes — entry, exit, duration, and errors are logged.
@log_call(LOG)
def update_examiner_notes(
    examination_id: str,
    notes: str,
    db_path: Path | None = None,
) -> bool:
    """Update examiner notes. Logs entry, exit, duration, and errors."""
    init_db(db_path)
    conn = _connect(db_path)
    try:
        cur = conn.execute(
            "UPDATE examinations SET examiner_notes = ? WHERE examination_id = ?",
            (str(notes or ""), examination_id),
        )
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


# TRACE: Delete examination — entry, exit, duration, and errors are logged.
@log_call(LOG)
def delete_examination(
    examination_id: str,
    db_path: Path | None = None,
) -> bool:
    """Delete examination. Logs entry, exit, duration, and errors."""
    init_db(db_path)
    conn = _connect(db_path)
    try:
        cur = conn.execute(
            "DELETE FROM examinations WHERE examination_id = ?",
            (examination_id,),
        )
        conn.commit()
        deleted = cur.rowcount > 0
        logger.info("delete_examination; deleted=%s", deleted)
        return deleted
    finally:
        conn.close()
