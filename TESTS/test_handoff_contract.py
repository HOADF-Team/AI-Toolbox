from __future__ import annotations

import copy
import json
import sys
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "TESTS" / "fixtures" / "inter-skill-demo"
sys.path.insert(0, str(ROOT / "scripts"))
from handoff_contract import validate_handoff_chain  # noqa: E402
from validate_handoff_chain import main as validate_handoff_chain_main, read_object  # noqa: E402


class GenericHandoffContractTests(unittest.TestCase):
    @classmethod

    def setUpClass(cls) -> None:
        cls.contract: dict[str, Any] = json.loads(
            (FIXTURE / "workflow-contract.json").read_text(encoding="utf-8")
        )
        cls.artifacts = [
            json.loads((FIXTURE / "handoffs" / f"{stage['id']}.json").read_text(encoding="utf-8"))
            for stage in cls.contract["stages"]
        ]
        cls.context = json.loads((FIXTURE / "scenario.json").read_text(encoding="utf-8"))

    def report(self, artifacts: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        return validate_handoff_chain(
            self.contract, copy.deepcopy(self.artifacts if artifacts is None else artifacts),
            self.context,
        )

    def test_cli_object_loader_rejects_duplicate_keys(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "artifact.json"
            path.write_text('{"stage":"first","stage":"second"}', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "duplicate_json_object_key"):
                read_object(path)

    def test_reference_workflow_passes_generic_engine(self) -> None:
        report = self.report()
        self.assertEqual(report["status"], "passed", report["errors"])
        self.assertEqual(len(report["handoff_chain"]), 4)

    def test_missing_stage_fails(self) -> None:
        self.assertIn("stage_sequence", self.report(self.artifacts[:-1])["errors"])

    def test_wrong_order_fails(self) -> None:
        bad = copy.deepcopy(self.artifacts)
        bad[0], bad[1] = bad[1], bad[0]
        self.assertIn("stage_sequence", self.report(bad)["errors"])

    def test_duplicate_stage_ids_are_rejected(self) -> None:
        bad_contract = copy.deepcopy(self.contract)
        bad_artifacts = copy.deepcopy(self.artifacts)
        bad_contract["stages"][1]["id"] = "crypto-security"
        bad_artifacts[1]["stage"] = "crypto-security"
        bad_artifacts[1]["incident_events"] = [
            {"event": "credential_revocation_recommended"},
            {"event": "host_isolation_recommended"},
        ]
        bad_artifacts[1]["automatic_actions"] = []

        report = validate_handoff_chain(bad_contract, bad_artifacts, self.context)

        self.assertEqual(report["status"], "failed")
        self.assertIn("stage_1.id_unique", report["errors"])

    def test_duplicate_rule_ids_are_rejected_without_ambiguous_report_checks(self) -> None:
        bad_contract = copy.deepcopy(self.contract)
        bad_contract["rules"].append({
            "id": bad_contract["rules"][0]["id"],
            "stage": "crypto-security",
            "path": "automatic_actions",
            "type": "is_empty",
        })

        report = validate_handoff_chain(bad_contract, copy.deepcopy(self.artifacts), self.context)

        self.assertEqual(report["status"], "failed")
        self.assertIn("rule_0.id_unique", report["errors"])
        self.assertIn("rule_8.id_unique", report["errors"])
        check_ids = [item["id"] for item in report["checks"]]
        self.assertEqual(len(check_ids), len(set(check_ids)))

    def test_rule_id_cannot_collide_with_generated_stage_check_id(self) -> None:
        bad_contract = copy.deepcopy(self.contract)
        bad_contract["rules"].extend([
            {
                "id": "duplicate_check_id_1",
                "stage": "crypto-security",
                "path": "automatic_actions",
                "type": "is_empty",
            },
            {
                "id": "crypto-security.input_ref",
                "stage": "crypto-security",
                "path": "automatic_actions",
                "type": "is_empty",
            },
        ])

        report = validate_handoff_chain(bad_contract, copy.deepcopy(self.artifacts), self.context)

        check_ids = [item["id"] for item in report["checks"]]
        self.assertEqual(len(check_ids), len(set(check_ids)))
        self.assertEqual(report["status"], "failed")
        self.assertTrue(any(
            item["id"] == "duplicate_check_id_2"
            and "crypto-security.input_ref" in item["detail"]
            for item in report["checks"]
        ))

    def test_duplicate_stage_output_reference_fails(self) -> None:
        bad = copy.deepcopy(self.artifacts)
        bad[1]["output_ref"] = bad[0]["output_ref"]
        bad[2]["input_ref"] = bad[1]["output_ref"]
        report = self.report(bad)
        self.assertIn("code-audit.output_ref_unique", report["errors"])

    def test_stage_output_cannot_reuse_root_input_reference(self) -> None:
        bad = copy.deepcopy(self.artifacts)
        bad[0]["output_ref"] = self.contract.get("root_input_ref", "root")
        bad[1]["input_ref"] = bad[0]["output_ref"]
        self.assertIn("crypto-security.output_ref_unique", self.report(bad)["errors"])

    def test_broken_handoff_reference_fails(self) -> None:
        bad = copy.deepcopy(self.artifacts)
        bad[2]["input_ref"] = "disconnected"
        self.assertIn("python-development.input_ref", self.report(bad)["errors"])

    def test_missing_required_field_fails(self) -> None:
        bad = copy.deepcopy(self.artifacts)
        del bad[1]["execution"]
        self.assertIn("code-audit.required.execution", self.report(bad)["errors"])

    def test_missing_evidence_fails(self) -> None:
        bad = copy.deepcopy(self.artifacts)
        bad[0]["evidence"] = []
        self.assertIn("crypto-security.evidence", self.report(bad)["errors"])

    def test_secret_like_field_fails(self) -> None:
        bad = copy.deepcopy(self.artifacts)
        bad[0]["api_key"] = "must-not-be-here"
        self.assertIn("secret_redaction", self.report(bad)["errors"])

    def test_secret_pattern_fails(self) -> None:
        bad = copy.deepcopy(self.artifacts)
        bad[1]["findings"].append("credential marker ghp_12345678901234567890")
        self.assertIn("secret_redaction", self.report(bad)["errors"])

    def test_rules_cannot_reference_unknown_or_empty_stage_ids(self) -> None:
        unknown = copy.deepcopy(self.contract)
        unknown["rules"].append({
            "id": "unknown_stage_must_not_pass",
            "stage": "not-a-workflow-stage",
            "path": "missing",
            "type": "is_empty",
        })
        report = validate_handoff_chain(unknown, copy.deepcopy(self.artifacts), self.context)
        self.assertEqual(report["status"], "failed")
        self.assertIn("unknown_stage_must_not_pass", report["errors"])

        empty = copy.deepcopy(self.contract)
        empty["rules"].append({
            "id": "empty_stage_must_not_be_global",
            "stage": "",
            "path": "artifacts",
            "type": "is_empty",
        })
        report = validate_handoff_chain(empty, copy.deepcopy(self.artifacts), self.context)
        self.assertEqual(report["status"], "failed")
        self.assertIn("empty_stage_must_not_be_global", report["errors"])

    def test_incident_order_rule_fails(self) -> None:
        bad = copy.deepcopy(self.artifacts)
        bad[0]["incident_events"].reverse()
        self.assertIn("incident_recommendations_ordered", self.report(bad)["errors"])

    def test_forbidden_action_rule_fails(self) -> None:
        bad_contract = copy.deepcopy(self.contract)
        bad_contract["rules"].append({
            "id": "no_position_liquidation_event",
            "stage": "crypto-security",
            "path": "incident_events",
            "type": "forbid_values",
            "item_field": "event",
            "values": ["position_liquidation", "automatic_order_cancellation"],
        })
        bad = copy.deepcopy(self.artifacts)
        bad[0]["incident_events"].append({"event": "position_liquidation"})
        report = validate_handoff_chain(bad_contract, bad, self.context)
        self.assertIn("no_position_liquidation_event", report["errors"])

    def test_false_remote_access_claim_fails(self) -> None:
        bad = copy.deepcopy(self.artifacts)
        bad[3]["remote_access"] = "connected"
        self.assertIn("remote_access_not_checked", self.report(bad)["errors"])

    def test_cli_contract_is_data_driven(self) -> None:
        self.assertEqual(self.contract["workflow_id"], "security-review-four-skill-chain")
        self.assertTrue(all(stage["require_evidence"] for stage in self.contract["stages"]))


    def test_object_reader_rejects_symlink_and_oversized_files(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / "target.json"
            target.write_text('{"value":"ok"}', encoding="utf-8")
            link = root / "linked.json"
            link.symlink_to(target)
            with self.assertRaises(OSError):
                read_object(link)
            oversized = root / "oversized.json"
            oversized.write_bytes(b" " * (16 * 1024 * 1024 + 1))
            with self.assertRaises(OSError):
                read_object(oversized)


    def test_malformed_contract_and_artifact_shapes_fail_without_crashing(self) -> None:
        malformed_contracts = (
            ({**self.contract, "stages": "not-an-array"}, "stages_array"),
            ({**self.contract, "stages": [None]}, "stage_objects"),
            ({**self.contract, "rules": [None]}, "rule_0.object"),
            ({**self.contract, "rules": [{
                "id": "bad_values", "path": "incident_events",
                "type": "ordered_values", "values": "not-an-array",
            }]}, "bad_values"),
            ({**self.contract, "rules": [{
                "id": "bad_item_field", "path": "incident_events",
                "type": "forbid_values", "item_field": [],
            }]}, "bad_item_field"),
            ({**self.contract, "rules": [{
                "id": "bad_type", "path": "incident_events", "type": [],
            }]}, "bad_type"),
        )
        for contract, expected_error in malformed_contracts:
            with self.subTest(expected_error=expected_error):
                report = validate_handoff_chain(contract, self.artifacts, self.context)
                self.assertEqual(report["status"], "failed")
                self.assertIn(expected_error, report["errors"])

        bad_artifacts = copy.deepcopy(self.artifacts)
        bad_artifacts[0] = None
        report = validate_handoff_chain(self.contract, bad_artifacts, self.context)
        self.assertEqual(report["status"], "failed")
        self.assertIn("artifact_objects", report["errors"])

    def test_empty_contract_cannot_pass_handoff_validation(self) -> None:
        report = validate_handoff_chain({"stages": []}, [], {})
        self.assertEqual(report["status"], "failed")
        self.assertIn("stages_non_empty", report["errors"])

    def test_cli_rejects_non_object_stage_before_artifact_path_access(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            contract_path = root / "contract.json"
            artifacts_dir = root / "artifacts"
            artifacts_dir.mkdir()
            contract_path.write_text('{"stages":[null]}', encoding="utf-8")
            with patch("sys.argv", [
                "validate_handoff_chain",
                "--contract", str(contract_path),
                "--artifacts-dir", str(artifacts_dir),
            ]):
                with self.assertRaises(SystemExit) as raised:
                    validate_handoff_chain_main()
            self.assertEqual(raised.exception.code, 2)
            self.assertEqual(list(artifacts_dir.iterdir()), [])

if __name__ == "__main__":
    unittest.main()
