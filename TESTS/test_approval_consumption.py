from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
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

    def test_memory_database_is_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "persistent_database"):
            SQLiteApprovalConsumptionStore(":memory:")


if __name__ == "__main__":
    unittest.main()
