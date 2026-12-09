from __future__ import annotations

import copy
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from artifact_provenance import validate_provenance_envelope  # noqa: E402

SHA = "a" * 40
DIGEST = "b" * 64
VALID = {
    "envelope_version": "1.0",
    "artifact_id": "artifact.security-risk-001",
    "artifact_type": "security.risk_assessment",
    "producer": {"kind": "skill", "id": "crypto-security", "version": "1.0", "revision": SHA},
    "source": {"repository": "HOADF-Team/Personal-AI-Library", "revision": SHA},
    "created_at": "2026-11-28T10:00:00Z",
    "inputs": [{"ref": "task.request", "artifact_type": "task.request"}],
    "payload": {"risk": "high"},
    "evidence": ["fixture:credential-log-observation"],
    "verification": {"status": "structurally_validated", "method": "unit-test",
                     "checked_at": "2026-11-28T10:01:00Z",
                     "limitations": ["synthetic fixture; no live system checked"]},
}


def make_v2():
    value = copy.deepcopy(VALID)
    value["envelope_version"] = "2.0"
    value["content_binding_version"] = "1"
    value["inputs"][0]["content_binding"] = {
        "ref": "task.request",
        "sha256": DIGEST,
        "size_bytes": 17,
        "media_type": "application/json",
        "storage_version": "generation-7",
    }
    value["payload"].update({
        "output_ref": "artifact:stage-output-1",
        "output_sha256": DIGEST,
        "output_size_bytes": 17,
        "output_media_type": "application/json",
        "output_storage_version": "generation-8",
    })
    return value


class ArtifactProvenanceTests(unittest.TestCase):
    def test_valid_envelope_passes(self):
        self.assertEqual(validate_provenance_envelope(VALID)["status"], "passed")

    def test_non_object_fails(self):
        self.assertIn("envelope_must_be_object", validate_provenance_envelope([])["errors"])

    def test_full_git_revision_required(self):
        bad = copy.deepcopy(VALID)
        bad["producer"]["revision"] = "abc123"
        self.assertIn("producer_revision_must_be_full_git_sha", validate_provenance_envelope(bad)["errors"])

    def test_timezone_aware_iso_timestamp_required(self):
        bad = copy.deepcopy(VALID)
        bad["created_at"] = "not-a-date"
        self.assertIn("created_at_must_be_iso8601_timestamp", validate_provenance_envelope(bad)["errors"])

    def test_naive_created_at_is_rejected(self):
        bad = copy.deepcopy(VALID)
        bad["created_at"] = "2026-11-28T10:00:00"
        self.assertIn("created_at_must_be_iso8601_timestamp", validate_provenance_envelope(bad)["errors"])

    def test_naive_verification_timestamp_is_rejected(self):
        bad = copy.deepcopy(VALID)
        bad["verification"]["checked_at"] = "2026-11-28T10:01:00"
        self.assertIn(
            "verification_checked_at_must_be_iso8601_timestamp",
            validate_provenance_envelope(bad)["errors"],
        )

    def test_explicit_utc_offset_is_accepted(self):
        valid = copy.deepcopy(VALID)
        valid["created_at"] = "2026-11-28T12:00:00+02:00"
        valid["verification"]["checked_at"] = "2026-11-28T10:01:00Z"
        self.assertEqual(validate_provenance_envelope(valid)["status"], "passed")

    def test_duplicate_input_refs_fail(self):
        bad = copy.deepcopy(VALID)
        bad["inputs"].append(copy.deepcopy(bad["inputs"][0]))
        self.assertIn("inputs_1_duplicate_ref", validate_provenance_envelope(bad)["errors"])

    def test_independent_verification_requires_verifier_and_evidence(self):
        bad = copy.deepcopy(VALID)
        bad["verification"]["status"] = "independently_verified"
        self.assertIn("independent_verification_requires_verifier", validate_provenance_envelope(bad)["errors"])

    def test_bad_payload_digest_fails(self):
        bad = copy.deepcopy(VALID)
        bad["payload_sha256"] = "not-a-digest"
        self.assertIn("payload_sha256_must_be_64_lowercase_hex", validate_provenance_envelope(bad)["errors"])

    def test_unknown_verification_state_fails(self):
        bad = copy.deepcopy(VALID)
        bad["verification"]["status"] = "trusted"
        self.assertIn("invalid_verification_status", validate_provenance_envelope(bad)["errors"])

    def test_valid_v2_content_bound_envelope_passes(self):
        report = validate_provenance_envelope(make_v2())
        self.assertEqual(report["status"], "passed", report["errors"])
        self.assertEqual(report["envelope_version"], "2.0")

    def test_v2_requires_content_binding_version(self):
        bad = make_v2()
        del bad["content_binding_version"]
        self.assertIn("unsupported_content_binding_version", validate_provenance_envelope(bad)["errors"])

    def test_v2_requires_input_content_binding(self):
        bad = make_v2()
        del bad["inputs"][0]["content_binding"]
        self.assertTrue(any(
            error.startswith("inputs_0_invalid_content_binding:")
            for error in validate_provenance_envelope(bad)["errors"]
        ))

    def test_v2_input_binding_ref_must_match_input_ref(self):
        bad = make_v2()
        bad["inputs"][0]["content_binding"]["ref"] = "artifact:other"
        self.assertIn("inputs_0_content_binding_ref_mismatch", validate_provenance_envelope(bad)["errors"])

    def test_v2_rejects_malformed_input_digest(self):
        bad = make_v2()
        bad["inputs"][0]["content_binding"]["sha256"] = "not-a-digest"
        self.assertTrue(any(
            error.startswith("inputs_0_invalid_content_binding:")
            for error in validate_provenance_envelope(bad)["errors"]
        ))

    def test_v2_rejects_boolean_size(self):
        bad = make_v2()
        bad["inputs"][0]["content_binding"]["size_bytes"] = True
        self.assertTrue(any(
            error.startswith("inputs_0_invalid_content_binding:")
            for error in validate_provenance_envelope(bad)["errors"]
        ))

    def test_v2_requires_signed_output_binding_fields(self):
        bad = make_v2()
        del bad["payload"]["output_sha256"]
        self.assertTrue(any(
            error.startswith("payload_missing_output_content_binding_fields:")
            for error in validate_provenance_envelope(bad)["errors"]
        ))

    def test_v2_rejects_mutable_output_storage_version(self):
        bad = make_v2()
        bad["payload"]["output_storage_version"] = "latest"
        self.assertTrue(any(
            error.startswith("payload_invalid_output_content_binding:")
            for error in validate_provenance_envelope(bad)["errors"]
        ))

    def test_unhashable_enum_fields_fail_closed(self):
        cases = (
            (VALID, "producer", "kind", [], "invalid_producer_kind"),
            (VALID, "verification", "status", {}, "invalid_verification_status"),
            (make_v2(), "producer", "kind", {}, "invalid_producer_kind"),
            (make_v2(), "verification", "status", [], "invalid_verification_status"),
        )
        for source, parent, field, value, expected_error in cases:
            with self.subTest(envelope_version=source["envelope_version"], field=field):
                bad = copy.deepcopy(source)
                bad[parent][field] = value
                report = validate_provenance_envelope(bad)
                self.assertEqual(report["status"], "failed")
                self.assertIn(expected_error, report["errors"])

    def test_unknown_envelope_version_fails_closed(self):
        bad = make_v2()
        bad["envelope_version"] = "3.0"
        self.assertIn("unsupported_envelope_version", validate_provenance_envelope(bad)["errors"])


if __name__ == "__main__":
    unittest.main()
