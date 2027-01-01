from __future__ import annotations

import base64
import hashlib
import json
import os
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "TESTS"))
from local_tsa_fixture import issue_local_rfc3161_timestamp  # noqa: E402
from artifact_integrity import IntegrityVerificationError, verify_integrity_bundle  # noqa: E402
from artifact_signing import (  # noqa: E402
    _read_ed25519_signature,
    _read_signing_private_key,
    create_integrity_bundle,
)
from trust_registry import public_key_fingerprint, resolve_trusted_key  # noqa: E402


class ArtifactSigningTests(unittest.TestCase):
    def test_signature_reader_rejects_non_64_byte_output(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "signature.bin"
            path.write_bytes(b"x" * 65)
            with self.assertRaisesRegex(
                IntegrityVerificationError, "openssl_signature_output_invalid"
            ):
                _read_ed25519_signature(path)

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.evidence_root = self.root / "evidence"
        self.evidence_root.mkdir()
        (self.evidence_root / "scan.txt").write_text("synthetic evidence\n", encoding="utf-8")
        self.private_key = self.root / "private.pem"
        self.public_key = self.root / "public.pem"
        subprocess.run(
            ["openssl", "genpkey", "-algorithm", "ED25519", "-out", str(self.private_key)],
            check=True, capture_output=True, timeout=15,
        )
        os.chmod(self.private_key, 0o600)
        subprocess.run(
            ["openssl", "pkey", "-in", str(self.private_key), "-pubout", "-out", str(self.public_key)],
            check=True, capture_output=True, timeout=15,
        )
        self.fingerprint = public_key_fingerprint(self.public_key)
        self.envelope = {
            "envelope_version": "1.0",
            "artifact_id": "artifact.signing-test",
            "artifact_type": "test.result",
            "producer": {"kind": "tool", "id": "test-tool", "version": "1", "revision": "a" * 40},
            "source": {"repository": "HOADF-Team/AI-Toolbox", "revision": "a" * 40},
            "created_at": "2026-11-28T10:00:00Z",
            "inputs": [{"ref": "fixture:input", "artifact_type": "test.input"}],
            "payload": {"result": "synthetic"},
            "evidence": ["evidence:scan"],
            "verification": {
                "status": "structurally_validated", "method": "test",
                "checked_at": "2026-11-28T10:01:00Z", "limitations": ["synthetic fixture"],
            },
        }

    def tearDown(self) -> None:
        self.temp.cleanup()

    def sign(self, **overrides):
        args = {
            "envelope": self.envelope,
            "key_id": "test-signing-key",
            "private_key": self.private_key,
            "trusted_public_key": self.public_key,
            "expected_public_key_sha256": self.fingerprint,
            "evidence_root": self.evidence_root,
            "evidence_paths": {"evidence:scan": "scan.txt"},
        }
        args.update(overrides)
        return create_integrity_bundle(**args)

    def test_signing_rejects_duplicate_evidence_references_before_reading(self) -> None:
        duplicate_envelope = {
            **self.envelope,
            "evidence": ["evidence:scan", "evidence:scan"],
        }
        with self.assertRaisesRegex(
            IntegrityVerificationError, "duplicate_envelope_evidence_reference"
        ):
            self.sign(envelope=duplicate_envelope)

    def test_created_bundle_passes_existing_verifier(self) -> None:
        bundle = self.sign()
        report = verify_integrity_bundle(
            self.envelope, bundle, self.public_key, "test-signing-key", self.evidence_root
        )
        self.assertEqual(report["status"], "verified")
        self.assertEqual(report["verified_evidence"], ["evidence:scan"])

    def test_registry_resolution_bytes_flow_directly_into_signing(self) -> None:
        key_root = self.root / "registry-keys"
        key_root.mkdir()
        registered_key = key_root / "approved.pub"
        registered_key.write_bytes(self.public_key.read_bytes())
        registry_path = self.root / "trust-registry.json"
        registry_path.write_text(
            json.dumps({
                "registry_version": "1.0",
                "keys": [{
                    "key_id": "test-signing-key",
                    "algorithm": "Ed25519",
                    "public_key_file": "approved.pub",
                    "public_key_sha256": self.fingerprint,
                    "status": "active",
                    "not_before": "2026-01-01T00:00:00Z",
                    "not_after": "2027-01-01T00:00:00Z",
                    "allowed_producers": ["test-producer"],
                    "allowed_artifact_types": ["test.result"],
                }],
            }),
            encoding="utf-8",
        )
        resolved = resolve_trusted_key(
            registry_path, key_root, "test-signing-key", "test-producer", "test.result",
            now=datetime(2026, 6, 1, 12, 0, tzinfo=timezone.utc),
        )
        pinned_key_bytes = base64.b64decode(
            resolved["trusted_public_key_base64"], validate=True
        )

        replacement_private = self.root / "replacement-registry-key.pem"
        replacement_public = self.root / "replacement-registry-key.pub"
        subprocess.run(
            ["openssl", "genpkey", "-algorithm", "ED25519", "-out", str(replacement_private)],
            check=True, capture_output=True, timeout=15,
        )
        subprocess.run(
            ["openssl", "pkey", "-in", str(replacement_private), "-pubout", "-out", str(replacement_public)],
            check=True, capture_output=True, timeout=15,
        )
        registered_key.write_bytes(replacement_public.read_bytes())

        bundle = self.sign(
            trusted_public_key=pinned_key_bytes,
            expected_public_key_sha256=resolved["public_key_sha256"],
        )
        report = verify_integrity_bundle(
            self.envelope, bundle, pinned_key_bytes, "test-signing-key", self.evidence_root
        )
        self.assertEqual(report["status"], "verified")
        self.assertNotEqual(registered_key.read_bytes(), pinned_key_bytes)

    def test_signing_accepts_pinned_registry_public_key_bytes(self) -> None:
        trusted_key_bytes = self.public_key.read_bytes()
        replacement = self.root / "replacement-public.pem"
        subprocess.run(
            ["openssl", "genpkey", "-algorithm", "ED25519", "-out", str(replacement)],
            check=True, capture_output=True, timeout=15,
        )
        os.chmod(replacement, 0o600)
        replacement_public = self.root / "replacement-public.pem.pub"
        subprocess.run(
            ["openssl", "pkey", "-in", str(replacement), "-pubout", "-out", str(replacement_public)],
            check=True, capture_output=True, timeout=15,
        )
        self.public_key.write_bytes(replacement_public.read_bytes())
        bundle = self.sign(trusted_public_key=trusted_key_bytes)
        report = verify_integrity_bundle(
            self.envelope, bundle, trusted_key_bytes, "test-signing-key", self.evidence_root
        )
        self.assertEqual(report["status"], "verified")

    def test_signing_uses_same_private_key_bytes_after_path_replacement(self) -> None:
        import artifact_signing

        other = self.root / "replacement.pem"
        subprocess.run(
            ["openssl", "genpkey", "-algorithm", "ED25519", "-out", str(other)],
            check=True, capture_output=True, timeout=15,
        )
        os.chmod(other, 0o600)
        original_read = artifact_signing._read_signing_private_key

        def read_then_replace(path: Path) -> bytes:
            key_bytes = original_read(path)
            path.write_bytes(other.read_bytes())
            return key_bytes

        with patch(
            "artifact_signing._read_signing_private_key",
            side_effect=read_then_replace,
        ):
            bundle = self.sign()
        report = verify_integrity_bundle(
            self.envelope, bundle, self.public_key, "test-signing-key", self.evidence_root
        )
        self.assertEqual(report["status"], "verified")

    def test_wrong_private_key_is_rejected(self) -> None:
        other = self.root / "other.pem"
        subprocess.run(
            ["openssl", "genpkey", "-algorithm", "ED25519", "-out", str(other)],
            check=True, capture_output=True, timeout=15,
        )
        os.chmod(other, 0o600)
        with self.assertRaisesRegex(
            IntegrityVerificationError, "signing_private_key_does_not_match_registered_key"
        ):
            self.sign(private_key=other)

    def test_private_key_parent_symlink_is_rejected(self) -> None:
        alias = self.root / "private-key-parent-alias"
        try:
            alias.symlink_to(self.root, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks are unavailable on this platform")
        with self.assertRaisesRegex(
            IntegrityVerificationError, "signing_private_key_unavailable_or_unsafe"
        ):
            _read_signing_private_key(alias / self.private_key.name)

    def test_private_key_with_open_permissions_is_rejected(self) -> None:
        os.chmod(self.private_key, 0o644)
        with self.assertRaisesRegex(
            IntegrityVerificationError, "signing_private_key_permissions_too_open"
        ):
            self.sign()

    def test_evidence_mapping_must_match_refs_exactly(self) -> None:
        with self.assertRaisesRegex(
            IntegrityVerificationError, "evidence_paths_must_match_envelope_refs_exactly"
        ):
            self.sign(evidence_paths={})

    def test_evidence_path_traversal_is_rejected(self) -> None:
        with self.assertRaisesRegex(
            IntegrityVerificationError, "evidence_path_must_be_relative_and_confined"
        ):
            self.sign(evidence_paths={"evidence:scan": "../outside.txt"})

    def test_evidence_symlink_is_rejected(self) -> None:
        link = self.evidence_root / "linked.txt"
        link.symlink_to(self.evidence_root / "scan.txt")
        with self.assertRaisesRegex(IntegrityVerificationError, "evidence_symlink_not_allowed"):
            self.sign(evidence_paths={"evidence:scan": "linked.txt"})

    def test_evidence_root_replacement_after_open_does_not_redirect_signed_bytes(self) -> None:
        import artifact_signing

        original_bytes = (self.evidence_root / "scan.txt").read_bytes()
        replacement = self.root / "replacement-evidence"
        original_confine = artifact_signing._confined_evidence_file
        replaced = False

        def replace_root_after_descriptor_open(root: Path, relative: str) -> Path:
            nonlocal replaced
            result = original_confine(root, relative)
            if not replaced:
                self.evidence_root.rename(replacement)
                self.evidence_root.mkdir()
                (self.evidence_root / "scan.txt").write_text(
                    "attacker replacement\n", encoding="utf-8"
                )
                replaced = True
            return result

        with patch(
            "artifact_signing._confined_evidence_file",
            side_effect=replace_root_after_descriptor_open,
        ):
            bundle = self.sign()

        self.assertTrue(replaced)
        self.assertEqual(
            bundle["statement"]["evidence"][0]["sha256"],
            hashlib.sha256(original_bytes).hexdigest(),
        )
        self.assertNotEqual(
            bundle["statement"]["evidence"][0]["sha256"],
            hashlib.sha256((self.evidence_root / "scan.txt").read_bytes()).hexdigest(),
        )

    def test_evidence_symlink_swap_after_path_validation_is_rejected(self) -> None:
        import artifact_signing

        evidence_path = self.evidence_root / "scan.txt"
        outside_path = self.root / "outside.txt"
        outside_path.write_text("outside evidence", encoding="utf-8")
        original_confine = artifact_signing._confined_evidence_file

        def swap_after_validation(root: Path, relative: str) -> Path:
            result = original_confine(root, relative)
            if relative == evidence_path.name:
                evidence_path.unlink()
                evidence_path.symlink_to(outside_path)
            return result

        with patch(
            "artifact_signing._confined_evidence_file",
            side_effect=swap_after_validation,
        ):
            with self.assertRaisesRegex(
                IntegrityVerificationError, "evidence_file_missing_or_unsafe"
            ):
                self.sign()

    def test_envelope_change_invalidates_created_bundle(self) -> None:
        bundle = self.sign()
        changed = {**self.envelope, "payload": {"result": "tampered"}}
        with self.assertRaisesRegex(
            IntegrityVerificationError, "artifact_envelope_digest_mismatch"
        ):
            verify_integrity_bundle(
                changed, bundle, self.public_key, "test-signing-key", self.evidence_root
            )


    def test_run_bound_signature_verifies_for_exact_context(self) -> None:
        context = {
            "run_id": "run-2026-11-28-001",
            "workflow_id": "security-review-four-skill-chain",
            "stage_id": "crypto-security",
            "skill_id": "crypto-security",
            "input_ref": "scenario:demo",
        }
        bundle = self.sign(execution_context=context, ttl_seconds=300)
        report = verify_integrity_bundle(
            self.envelope, bundle, self.public_key, "test-signing-key", self.evidence_root,
            expected_execution_context=context, max_age_seconds=300,
        )
        self.assertEqual(report["replay_protection"], "run_stage_bound_and_time_limited")

    def test_artifact_verifier_accepts_real_local_rfc3161_signature_timestamp(self) -> None:
        bundle = self.sign()
        signature = base64.b64decode(bundle["signature"], validate=True)
        response, ca_bundle, tsa_cert = issue_local_rfc3161_timestamp(
            signature, self.root / "local-tsa"
        )
        report = verify_integrity_bundle(
            self.envelope,
            bundle,
            self.public_key,
            "test-signing-key",
            self.evidence_root,
            timestamp_response=response,
            timestamp_ca_file=ca_bundle,
            timestamp_untrusted_chain_file=tsa_cert,
            require_trusted_timestamp=True,
        )
        self.assertEqual(report["status"], "verified")
        self.assertEqual(report["trusted_timestamp"]["status"], "verified")
        self.assertEqual(
            report["trusted_timestamp"]["verification"],
            "openssl_ts_verify_with_host_supplied_ca_at_authenticated_gen_time",
        )
        self.assertTrue(report["trusted_timestamp"]["gen_time"].endswith("+00:00"))

    def test_trusted_timestamp_must_fall_inside_signed_execution_window(self) -> None:
        context = {
            "run_id": "run-timestamp-window",
            "workflow_id": "workflow-a",
            "stage_id": "stage-a",
            "skill_id": "skill-a",
            "input_ref": "input-a",
        }
        bundle = self.sign(execution_context=context, ttl_seconds=300)
        issued = datetime.fromisoformat(
            bundle["statement"]["execution_context"]["issued_at"].replace("Z", "+00:00")
        )
        response = self.root / "artifact.tsr"
        ca_bundle = self.root / "tsa-ca.pem"
        response.write_bytes(b"synthetic timestamp response")
        ca_bundle.write_text("synthetic TSA trust fixture\n", encoding="utf-8")
        with patch(
            "trust_registry_history.verify_rfc3161_timestamp",
            return_value={
                "status": "verified",
                "gen_time": (issued - timedelta(seconds=1)).isoformat(),
                "verification": "openssl_ts_verify_with_host_supplied_ca",
            },
        ):
            with self.assertRaisesRegex(
                IntegrityVerificationError, "trusted_timestamp_outside_execution_context_window"
            ):
                verify_integrity_bundle(
                    self.envelope, bundle, self.public_key, "test-signing-key",
                    self.evidence_root,
                    expected_execution_context=context,
                    timestamp_response=response,
                    timestamp_ca_file=ca_bundle,
                    require_trusted_timestamp=True,
                    now=issued + timedelta(seconds=10),
                )

    def test_signature_replay_in_another_run_is_rejected(self) -> None:
        context = {
            "run_id": "run-original",
            "workflow_id": "workflow-a",
            "stage_id": "stage-a",
            "skill_id": "skill-a",
            "input_ref": "input-a",
        }
        bundle = self.sign(execution_context=context)
        replay_context = {**context, "run_id": "run-replay"}
        with self.assertRaisesRegex(
            IntegrityVerificationError, "signed_execution_context_mismatch:run_id"
        ):
            verify_integrity_bundle(
                self.envelope, bundle, self.public_key, "test-signing-key", self.evidence_root,
                expected_execution_context=replay_context,
            )

    def test_signature_replay_for_another_stage_is_rejected(self) -> None:
        context = {
            "run_id": "run-a",
            "workflow_id": "workflow-a",
            "stage_id": "stage-a",
            "skill_id": "skill-a",
            "input_ref": "input-a",
        }
        bundle = self.sign(execution_context=context)
        replay_context = {**context, "stage_id": "stage-b"}
        with self.assertRaisesRegex(
            IntegrityVerificationError, "signed_execution_context_mismatch:stage_id"
        ):
            verify_integrity_bundle(
                self.envelope, bundle, self.public_key, "test-signing-key", self.evidence_root,
                expected_execution_context=replay_context,
            )

    def test_expired_run_bound_signature_is_rejected(self) -> None:
        context = {
            "run_id": "run-expired",
            "workflow_id": "workflow-a",
            "stage_id": "stage-a",
            "skill_id": "skill-a",
            "input_ref": "input-a",
        }
        bundle = self.sign(execution_context=context, ttl_seconds=60)
        with self.assertRaisesRegex(IntegrityVerificationError, "signed_execution_context_expired"):
            verify_integrity_bundle(
                self.envelope, bundle, self.public_key, "test-signing-key", self.evidence_root,
                expected_execution_context=context,
                now=datetime.now(timezone.utc) + timedelta(seconds=61),
            )

    def test_run_bound_signature_rejects_ttl_above_verifier_policy(self) -> None:
        context = {
            "run_id": "run-long",
            "workflow_id": "workflow-a",
            "stage_id": "stage-a",
            "skill_id": "skill-a",
            "input_ref": "input-a",
        }
        bundle = self.sign(execution_context=context, ttl_seconds=1200)
        with self.assertRaisesRegex(
            IntegrityVerificationError, "execution_context_ttl_exceeds_policy"
        ):
            verify_integrity_bundle(
                self.envelope, bundle, self.public_key, "test-signing-key", self.evidence_root,
                expected_execution_context=context, max_age_seconds=900,
            )


    def test_signing_key_is_not_read_before_evidence_validation(self) -> None:
        missing_evidence_root = self.root / "missing-evidence"
        with patch("artifact_signing._read_signing_private_key") as read_key:
            with self.assertRaisesRegex(
                IntegrityVerificationError, "evidence_root_unavailable_or_unsafe"
            ):
                self.sign(evidence_root=missing_evidence_root)
        read_key.assert_not_called()

    def test_signing_key_buffer_is_zeroed_after_snapshot_and_signing(self) -> None:
        import artifact_signing

        captured_buffers: list[bytearray] = []
        real_write = artifact_signing._write_private_key_snapshot

        def capture_buffer(path: Path, key_bytes: bytes | bytearray) -> None:
            self.assertIsInstance(key_bytes, bytearray)
            captured_buffers.append(key_bytes)
            real_write(path, key_bytes)

        with patch(
            "artifact_signing._write_private_key_snapshot", side_effect=capture_buffer
        ):
            self.sign()

        self.assertEqual(len(captured_buffers), 1)
        self.assertEqual(captured_buffers[0], bytearray(len(captured_buffers[0])))

    def test_signing_key_buffer_is_zeroed_when_openssl_validation_is_interrupted(self) -> None:
        import artifact_signing

        captured_buffers: list[bytearray] = []
        real_write = artifact_signing._write_private_key_snapshot

        def capture_buffer(path: Path, key_bytes: bytes | bytearray) -> None:
            self.assertIsInstance(key_bytes, bytearray)
            captured_buffers.append(key_bytes)
            real_write(path, key_bytes)

        with patch(
            "artifact_signing._write_private_key_snapshot", side_effect=capture_buffer
        ), patch(
            "artifact_signing._private_key_matches_registry", side_effect=KeyboardInterrupt
        ):
            with self.assertRaises(KeyboardInterrupt):
                self.sign()

        self.assertEqual(len(captured_buffers), 1)
        self.assertEqual(captured_buffers[0], bytearray(len(captured_buffers[0])))

    def _assert_temporary_key_directory_removed(self, failure, expected_error=None) -> None:
        import artifact_signing

        real_temporary_directory = artifact_signing.tempfile.TemporaryDirectory
        created_directories: list[Path] = []

        def track_temporary_directory(*args, **kwargs):
            temporary_directory = real_temporary_directory(*args, **kwargs)
            created_directories.append(Path(temporary_directory.name))
            return temporary_directory

        with patch(
            "artifact_signing.tempfile.TemporaryDirectory",
            side_effect=track_temporary_directory,
        ), patch("artifact_signing._private_key_matches_registry", return_value=None), patch(
            "artifact_signing.run_bounded_process", side_effect=failure
        ):
            if expected_error is None:
                with self.assertRaises(KeyboardInterrupt):
                    self.sign()
            else:
                with self.assertRaisesRegex(IntegrityVerificationError, expected_error):
                    self.sign()

        self.assertEqual(len(created_directories), 1)
        self.assertFalse(created_directories[0].exists())

    def test_temporary_private_key_is_removed_when_openssl_validation_fails(self) -> None:
        import artifact_signing

        failure = subprocess.CalledProcessError(1, ["openssl", "pkey"])
        real_temporary_directory = artifact_signing.tempfile.TemporaryDirectory
        created_directories: list[Path] = []

        def track_temporary_directory(*args, **kwargs):
            temporary_directory = real_temporary_directory(*args, **kwargs)
            created_directories.append(Path(temporary_directory.name))
            return temporary_directory

        with patch(
            "artifact_signing.tempfile.TemporaryDirectory",
            side_effect=track_temporary_directory,
        ), patch("artifact_signing.run_bounded_process", side_effect=failure):
            with self.assertRaisesRegex(
                IntegrityVerificationError, "signing_key_validation_unavailable"
            ):
                self.sign()

        self.assertEqual(len(created_directories), 1)
        self.assertFalse(created_directories[0].exists())

    def test_temporary_private_key_is_removed_when_openssl_signing_fails(self) -> None:
        failure = subprocess.CalledProcessError(1, ["openssl", "pkeyutl"])
        self._assert_temporary_key_directory_removed(
            failure, "openssl_signing_unavailable_or_failed"
        )

    def test_temporary_private_key_is_removed_when_operation_is_interrupted(self) -> None:
        self._assert_temporary_key_directory_removed(KeyboardInterrupt())


if __name__ == "__main__":
    unittest.main()
