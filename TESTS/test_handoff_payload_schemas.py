from __future__ import annotations

import copy
import json
from contextlib import redirect_stdout
from io import StringIO
from unittest.mock import patch
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "TESTS" / "fixtures" / "inter-skill-demo"
sys.path.insert(0, str(ROOT / "scripts"))
from handoff_payload_schemas import load_json, validate_payload_schemas, validate_stage_payloads  # noqa: E402
from validate_handoff_payloads import main as validate_handoff_payloads_main  # noqa: E402


class HandoffPayloadSchemaTests(unittest.TestCase):
    @classmethod

    def setUpClass(cls) -> None:
        cls.workflow = json.loads((ROOT / "CATALOG" / "workflows" / "workflows.json").read_text(encoding="utf-8"))["workflows"][0]
        cls.interfaces = json.loads((ROOT / "CATALOG" / "skill-interfaces.json").read_text(encoding="utf-8"))
        cls.schemas = json.loads((ROOT / "CATALOG" / "handoff-payload-schemas.json").read_text(encoding="utf-8"))
        cls.artifacts = [json.loads((FIXTURE / "handoffs" / f"{stage['id']}.json").read_text(encoding="utf-8")) for stage in cls.workflow["stages"]]

    def report(self, artifacts=None):
        return validate_stage_payloads(self.workflow, self.interfaces, self.schemas,
                                       copy.deepcopy(self.artifacts if artifacts is None else artifacts))

    def test_json_loader_rejects_duplicate_nested_keys(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "schema.json"
            path.write_text('{"outer":{"field":1,"field":2}}', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "duplicate_json_object_key"):
                load_json(path)

    def test_json_loader_rejects_symlink_and_oversized_files(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / "target.json"
            target.write_text('{"schema_version":"1.0"}', encoding="utf-8")
            link = root / "link.json"
            link.symlink_to(target)
            with self.assertRaises(OSError):
                load_json(link)
            oversized = root / "oversized.json"
            oversized.write_bytes(b" " * (16 * 1024 * 1024 + 1))
            with self.assertRaises(OSError):
                load_json(oversized)

    def test_schema_catalog_valid(self):
        self.assertEqual(validate_payload_schemas(self.schemas)["status"], "passed")

    def test_required_flag_must_be_boolean(self):
        bad = copy.deepcopy(self.schemas)
        bad["artifacts"][0]["required"] = "yes"
        self.assertIn("artifact_schema_0:required_must_be_boolean",
                      validate_payload_schemas(bad)["errors"])

    def test_nested_schema_required_field_must_be_declared(self):
        bad = copy.deepcopy(self.schemas)
        bad["artifacts"][2]["items"]["required"].append("missing_property")
        self.assertTrue(any("required_property_not_declared" in error
                            for error in validate_payload_schemas(bad)["errors"]))

    def test_schema_rejects_unsupported_keywords(self):
        bad = copy.deepcopy(self.schemas)
        bad["artifacts"][0]["pattern"] = ".*"
        self.assertTrue(any("unsupported_schema_keywords" in error
                            for error in validate_payload_schemas(bad)["errors"]))

    def test_schema_rejects_enum_type_mismatch(self):
        bad = copy.deepcopy(self.schemas)
        bad["artifacts"][0]["enum"] = [False]
        self.assertIn("artifact_schema_0:enum_value_type_mismatch",
                      validate_payload_schemas(bad)["errors"])

    def test_reference_fixture_payloads_pass(self):
        report = self.report()
        self.assertEqual(report["status"], "passed", report["errors"])

    def test_missing_required_field_fails(self):
        bad = copy.deepcopy(self.artifacts)
        del bad[0]["risk"]
        self.assertIn("crypto-security.security.risk_assessment.risk:missing_required", self.report(bad)["errors"])

    def test_wrong_primitive_type_fails(self):
        bad = copy.deepcopy(self.artifacts)
        bad[2]["fixture_dependencies_installed"] = "false"
        self.assertTrue(any("expected_boolean" in error for error in self.report(bad)["errors"]))

    def test_boolean_is_not_accepted_as_integer(self):
        bad_schema = {"type": "integer"}
        from handoff_payload_schemas import _validate_value
        self.assertIn("value:expected_integer", _validate_value(True, bad_schema, "value"))

    def test_nested_array_item_type_fails(self):
        bad = copy.deepcopy(self.artifacts)
        bad[0]["incident_events"][0]["mode"] = 42
        self.assertTrue(any("expected_string" in error for error in self.report(bad)["errors"]))

    def test_enum_violation_fails(self):
        bad = copy.deepcopy(self.artifacts)
        bad[3]["production_changes"] = "performed"
        self.assertTrue(any("value_not_in_enum" in error for error in self.report(bad)["errors"]))

    def test_duplicate_stage_artifact_fails(self):
        bad = copy.deepcopy(self.artifacts)
        bad.append(copy.deepcopy(bad[0]))
        self.assertTrue(any("duplicate_stage_artifact" in error for error in self.report(bad)["errors"]))



    def test_empty_workflow_cannot_pass_payload_validation(self) -> None:
        empty_workflow = {"workflow_id": "empty", "stages": []}
        report = validate_stage_payloads(
            empty_workflow, self.interfaces, self.schemas, []
        )
        self.assertEqual(report["status"], "failed")
        self.assertIn("workflow_stages_must_be_non_empty_array", report["errors"])

    def test_schema_with_unhashable_type_fails_without_exception(self) -> None:
        malformed = copy.deepcopy(self.schemas)
        malformed["artifacts"][0]["type"] = []
        report = validate_payload_schemas(malformed)
        self.assertEqual(report["status"], "failed")
        self.assertIn("artifact_schema_0:unsupported_type", report["errors"])

    def test_malformed_interface_and_artifact_records_fail_closed(self) -> None:
        bad_interfaces = copy.deepcopy(self.interfaces)
        bad_interfaces["interfaces"][0]["skill_id"] = []
        report = validate_stage_payloads(
            self.workflow, bad_interfaces, self.schemas, self.artifacts
        )
        self.assertEqual(report["status"], "failed")
        self.assertIn("interface_0_invalid_skill_id", report["errors"])

        bad_artifacts = copy.deepcopy(self.artifacts)
        bad_artifacts[0]["stage"] = []
        report = validate_stage_payloads(
            self.workflow, self.interfaces, self.schemas, bad_artifacts
        )
        self.assertEqual(report["status"], "failed")
        self.assertIn("artifact_0_invalid_stage_id", report["errors"])

    def test_workflow_required_fields_must_match_schema_registry(self) -> None:
        added = copy.deepcopy(self.workflow)
        added["stages"][0]["required_fields"].append("field_missing_from_schema")
        report = validate_stage_payloads(added, self.interfaces, self.schemas, self.artifacts)
        self.assertEqual(report["status"], "failed")
        self.assertIn("crypto-security:required_fields_schema_mismatch", report["errors"])

        removed = copy.deepcopy(self.workflow)
        removed["stages"][0]["required_fields"].remove("risk")
        report = validate_stage_payloads(removed, self.interfaces, self.schemas, self.artifacts)
        self.assertEqual(report["status"], "failed")
        self.assertIn("crypto-security:required_fields_schema_mismatch", report["errors"])

        malformed = copy.deepcopy(self.workflow)
        malformed["stages"][0]["required_fields"] = ["risk", []]
        report = validate_stage_payloads(malformed, self.interfaces, self.schemas, self.artifacts)
        self.assertEqual(report["status"], "failed")
        self.assertIn("crypto-security:invalid_required_fields", report["errors"])

    def test_missing_and_unexpected_stage_artifacts_fail(self) -> None:
        missing = copy.deepcopy(self.artifacts[:-1])
        report = self.report(missing)
        self.assertEqual(report["status"], "failed")
        self.assertTrue(any("missing_stage_artifacts" in error for error in report["errors"]))

        unexpected = copy.deepcopy(self.artifacts)
        unexpected[0]["stage"] = "unlisted-stage"
        report = self.report(unexpected)
        self.assertEqual(report["status"], "failed")
        self.assertTrue(any("unexpected_stage_artifacts" in error for error in report["errors"]))

    def test_cli_rejects_empty_workflow(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            workflow_path = root / "workflows.json"
            interfaces_path = root / "interfaces.json"
            schemas_path = root / "schemas.json"
            artifacts_dir = root / "artifacts"
            artifacts_dir.mkdir()
            workflow_path.write_text(json.dumps({
                "workflows": [{
                    "workflow_id": "empty",
                    "catalog_status": "reviewed_fixture",
                    "stages": [],
                }]
            }), encoding="utf-8")
            interfaces_path.write_text(json.dumps(self.interfaces), encoding="utf-8")
            schemas_path.write_text(json.dumps(self.schemas), encoding="utf-8")
            stdout = StringIO()
            with patch("sys.argv", [
                "validate_handoff_payloads",
                "--workflow", str(workflow_path),
                "--interfaces", str(interfaces_path),
                "--schemas", str(schemas_path),
                "--artifacts-dir", str(artifacts_dir),
            ]), redirect_stdout(stdout):
                result = validate_handoff_payloads_main()
            self.assertEqual(result, 1)
            self.assertIn("workflow_stages_must_be_non_empty_array", stdout.getvalue())

    def test_cli_json_reader_rejects_symlink_and_oversized_files(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / "target.json"
            target.write_text('{"value":"ok"}', encoding="utf-8")
            link = root / "linked.json"
            link.symlink_to(target)
            with self.assertRaises(OSError):
                load_json(link)
            oversized = root / "oversized.json"
            oversized.write_bytes(b" " * (16 * 1024 * 1024 + 1))
            with self.assertRaises(OSError):
                load_json(oversized)

if __name__ == "__main__":
    unittest.main()
