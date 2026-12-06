"""Durable, atomic single-use consumption for host-issued workflow approvals.

The host owns the database path, its filesystem permissions, backup policy, and
approval authenticity verification. This module provides replay-safe consumption,
not user authentication or authorization policy.
"""
from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from typing import Any, Protocol


class ApprovalReplayError(ValueError):
    """Raised when an approval ID has already been consumed."""


class ApprovalConsumptionStore(Protocol):
    """Host-provided durable store for atomically consuming approval records."""

    def consume_many(
        self, approvals: Sequence[dict[str, Any]], context: dict[str, str]
    ) -> None:
        """Atomically consume all approval IDs, or consume none."""


class SQLiteApprovalConsumptionStore:
    """SQLite-backed single-use ledger shared by processes using the same database.

    The database must reside on a trusted local filesystem that supports SQLite
    locking. Do not use an in-memory database: it cannot survive process restart.
    """

    def __init__(self, database_path: str | Path) -> None:
        self.database_path = Path(database_path)
        if str(database_path) == ":memory:":
            raise ValueError("approval_store_requires_persistent_database")
        if self.database_path.exists() and self.database_path.is_symlink():
            raise ValueError("approval_store_database_must_not_be_symlink")
        if not self.database_path.parent.exists() or not self.database_path.parent.is_dir():
            raise ValueError("approval_store_parent_directory_unavailable")
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(
            self.database_path, timeout=15, isolation_level=None
        )
        connection.execute("PRAGMA busy_timeout = 15000")
        return connection

    def _initialize(self) -> None:
        connection = self._connect()
        try:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS consumed_approvals (
                    approval_id TEXT PRIMARY KEY,
                    context_json TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    consumed_at TEXT NOT NULL
                )
                """
            )
        finally:
            connection.close()

    def consume_many(
        self, approvals: Sequence[dict[str, Any]], context: dict[str, str]
    ) -> None:
        if not approvals:
            return
        if not isinstance(context, dict) or not context:
            raise ValueError("approval_consumption_context_required")
        context_json = json.dumps(
            context, sort_keys=True, separators=(",", ":"), ensure_ascii=True
        )
        consumed_at = datetime.now(timezone.utc).isoformat()
        rows: list[tuple[str, str, str, str]] = []
        seen: set[str] = set()
        for approval in approvals:
            if not isinstance(approval, dict):
                raise ValueError("approval_record_not_object")
            approval_id = approval.get("approval_id")
            expires_at = approval.get("expires_at")
            if not isinstance(approval_id, str) or not approval_id.strip():
                raise ValueError("approval_id_missing")
            if approval_id in seen:
                raise ApprovalReplayError("approval_reused_in_consumption_batch")
            if not isinstance(expires_at, str) or not expires_at.strip():
                raise ValueError("approval_expiry_missing")
            seen.add(approval_id)
            record_context = {
                **context,
                "stage_id": str(approval.get("stage_id", "")),
                "action": str(approval.get("action", "")),
            }
            record_context_json = json.dumps(
                record_context, sort_keys=True, separators=(",", ":"), ensure_ascii=True
            )
            rows.append((approval_id, record_context_json, expires_at, consumed_at))

        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            try:
                connection.executemany(
                    """
                    INSERT INTO consumed_approvals
                        (approval_id, context_json, expires_at, consumed_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    rows,
                )
            except sqlite3.IntegrityError as exc:
                connection.rollback()
                raise ApprovalReplayError("approval_already_consumed") from exc
            connection.commit()
        except Exception:
            if connection.in_transaction:
                connection.rollback()
            raise
        finally:
            connection.close()
