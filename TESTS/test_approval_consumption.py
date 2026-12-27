from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from approval_consumption import ApprovalReplayError, SQLiteApprovalConsumptionStore


class SQLiteApprovalConsumptionTests(unittest.TestCase):
    def test_concurrent_consumption_allows_exactly_one_winner(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            database = Path(temp_dir) / "shared-ledger.sqlite3"
            stores = [
                SQLiteApprovalConsumptionStore(database),
                SQLiteApprovalConsumptionStore(database),
            ]
            approval = {
                "approval_id": "approval-concurrent-001",
                "stage_id": "stage-a",
                "action": "remote_access",
                "expires_at": "2099-12-31T23:59:59Z",
            }
            context = {
                "run_id": "run-concurrent-001",
                "workflow_id": "workflow-a",
                "task_ref": "task-a",
                "stage_id": "stage-a",
            }
            barrier = threading.Barrier(2)

            def consume(store: SQLiteApprovalConsumptionStore) -> str:
                barrier.wait(timeout=5)
                try:
                    store.consume_many([approval], context)
                except ApprovalReplayError:
                    return "replay"
                return "consumed"

            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(consume, stores))
            for store in stores:
                store.close()
            self.assertCountEqual(results, ["consumed", "replay"])

    def test_batch_consumption_rolls_back_when_any_id_was_used(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            database = Path(temp_dir) / "atomic-ledger.sqlite3"
            store = SQLiteApprovalConsumptionStore(database)
            context = {"run_id": "run-atomic", "workflow_id": "workflow-a", "task_ref": "task-a"}
            already_used = {
                "approval_id": "approval-used",
                "stage_id": "stage-a",
                "action": "remote_access",
                "expires_at": "2099-12-31T23:59:59Z",
            }
            new_id = {
                "approval_id": "approval-new",
                "stage_id": "stage-a",
                "action": "configure",
                "expires_at": "2099-12-31T23:59:59Z",
            }
            store.consume_many([already_used], context)
            with self.assertRaises(ApprovalReplayError):
                store.consume_many([new_id, already_used], context)
            # The first insert in the failed batch must have rolled back.
            store.consume_many([new_id], context)
            store.close()

    def test_same_store_serializes_concurrent_thread_calls(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            store = SQLiteApprovalConsumptionStore(Path(temp_dir) / "threaded-ledger.sqlite3")
            context = {"run_id": "run-threaded", "workflow_id": "workflow-a", "task_ref": "task-a"}
            approvals = [
                {
                    "approval_id": f"approval-thread-{index}",
                    "stage_id": "stage-a",
                    "action": "configure",
                    "expires_at": "2099-12-31T23:59:59Z",
                }
                for index in range(4)
            ]
            with ThreadPoolExecutor(max_workers=4) as pool:
                list(pool.map(lambda approval: store.consume_many([approval], context), approvals))
            store.close()

    def test_store_rejects_use_from_another_process(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            store = SQLiteApprovalConsumptionStore(Path(temp_dir) / "forked-ledger.sqlite3")
            owner_pid = store._owner_pid
            store._owner_pid = owner_pid + 1
            approval = {
                "approval_id": "approval-after-fork",
                "stage_id": "stage-a",
                "action": "configure",
                "expires_at": "2099-12-31T23:59:59Z",
            }
            with self.assertRaisesRegex(RuntimeError, "approval_store_cannot_be_reused_after_fork"):
                store.consume_many([approval], {"run_id": "run-forked"})
            store._owner_pid = owner_pid
            store.close()

    def test_closed_store_rejects_further_consumption(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            store = SQLiteApprovalConsumptionStore(Path(temp_dir) / "closed-ledger.sqlite3")
            store.close()
            approval = {
                "approval_id": "approval-after-close",
                "stage_id": "stage-a",
                "action": "configure",
                "expires_at": "2099-12-31T23:59:59Z",
            }
            with self.assertRaisesRegex(RuntimeError, "approval_store_closed"):
                store.consume_many([approval], {"run_id": "run-closed"})

    @unittest.skipUnless(os.name == "posix", "POSIX permits replacing an open SQLite pathname")
    def test_replacing_database_path_with_symlink_does_not_redirect_store(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            database = Path(temp_dir) / "ledger.sqlite3"
            target = Path(temp_dir) / "attacker-target.sqlite3"
            original = Path(temp_dir) / "original-ledger.sqlite3"
            connection = sqlite3.connect(database)
            try:
                initial_journal_mode = connection.execute("PRAGMA journal_mode = WAL").fetchone()[0]
            finally:
                connection.close()
            self.assertEqual(initial_journal_mode, "wal")

            store = SQLiteApprovalConsumptionStore(database)
            connection = sqlite3.connect(database)
            try:
                journal_mode = connection.execute("PRAGMA journal_mode").fetchone()[0]
            finally:
                connection.close()
            self.assertEqual(journal_mode, "delete")

            with sqlite3.connect(target) as connection:
                connection.execute(
                    """
                    CREATE TABLE consumed_approvals (
                        approval_id TEXT PRIMARY KEY,
                        context_json TEXT NOT NULL,
                        expires_at TEXT NOT NULL,
                        consumed_at TEXT NOT NULL
                    )
                    """
                )

            database.rename(original)
            database.symlink_to(target)
            approval = {
                "approval_id": "approval-symlink-001",
                "stage_id": "stage-a",
                "action": "configure",
                "expires_at": "2099-12-31T23:59:59Z",
            }
            context = {"run_id": "run-symlink", "workflow_id": "workflow-a", "task_ref": "task-a"}

            with self.assertRaises(sqlite3.OperationalError):
                store.consume_many([approval], context)
            store.close()

            with sqlite3.connect(target) as connection:
                target_count = connection.execute(
                    "SELECT COUNT(*) FROM consumed_approvals"
                ).fetchone()[0]
            with sqlite3.connect(original) as connection:
                original_count = connection.execute(
                    "SELECT COUNT(*) FROM consumed_approvals"
                ).fetchone()[0]

            self.assertEqual(target_count, 0)
            self.assertEqual(original_count, 0)

    def test_memory_database_is_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "persistent_database"):
            SQLiteApprovalConsumptionStore(":memory:")


if __name__ == "__main__":
    unittest.main()
