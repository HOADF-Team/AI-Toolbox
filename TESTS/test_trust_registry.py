from __future__ import annotations

import base64

import json
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from datetime import datetime, timezone
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from trust_registry import (  # noqa: E402
    TrustRegistryError,
    public_key_fingerprint,
    resolve_trusted_key,
)


class TrustRegistryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.key_root = self.root / "keys"
        self.key_root.mkdir()
        self.private_key = self.root / "private.pem"
        self.public_key = self.key_root / "approved.pub"
        subprocess.run(
            ["openssl", "genpkey", "-algorithm", "ED25519", "-out", str(self.private_key)],
            check=True, capture_output=True, timeout=15,
        )
        subprocess.run(
            ["openssl", "pkey", "-in", str(self.private_key), "-pubout", "-out", str(self.public_key)],
            check=True, capture_output=True, timeout=15,
        )
        self.registry_path = self.root / "trust-registry.json"
        self.now = datetime(2026, 11, 28, 12, 0, tzinfo=timezone.utc)
        self.entry = {
            "key_id": "runtime-signing-2026-01",
            "algorithm": "Ed25519",
            "public_key_file": "approved.pub",
            "public_key_sha256": public_key_fingerprint(self.public_key),
            "status": "active",
            "not_before": "2026-01-01T00:00:00Z",
            "not_after": "2027-01-01T00:00:00Z",
            "allowed_producers": ["crypto-security"],
            "allowed_artifact_types": ["security.review"],
        }
        self.write_registry([self.entry])

    def tearDown(self) -> None:
        self.temp.cleanup()

    def write_registry(self, entries) -> None:
        self.registry_path.write_text(
            json.dumps({"registry_version": "1.0", "keys": entries}),
            encoding="utf-8",
        )

    def resolve(
        self, key_id="runtime-signing-2026-01", producer="crypto-security",
        artifact="security.review", verification_mode="current", signed_at=None,
    ):
        return resolve_trusted_key(
            self.registry_path, self.key_root, key_id, producer, artifact, self.now,
            verification_mode, signed_at,
        )

    def test_active_key_with_matching_fingerprint_and_scope_passes(self) -> None:
        result = self.resolve()
        self.assertEqual(result["status"], "active")
        self.assertEqual(result["public_key_sha256"], self.entry["public_key_sha256"])
        self.assertEqual(base64.b64decode(result["trusted_public_key_base64"], validate=True), self.public_key.read_bytes())

    def test_registry_revocation_is_reloaded_between_resolutions(self) -> None:
        first = self.resolve()
        self.assertEqual(first["status"], "active")

        self.public_key.write_text("replaced after first resolution", encoding="utf-8")
        self.write_registry([{**self.entry, "status": "revoked"}])

        with self.assertRaisesRegex(TrustRegistryError, "signing_key_revoked"):
            self.resolve()

    def test_revoked_key_is_rejected(self) -> None:
        entry = {**self.entry, "status": "revoked"}
        self.write_registry([entry])
        with self.assertRaisesRegex(TrustRegistryError, "signing_key_revoked"):
            self.resolve()

    def test_retired_key_is_rejected(self) -> None:
        self.write_registry([{**self.entry, "status": "retired"}])
        with self.assertRaisesRegex(TrustRegistryError, "signing_key_not_active"):
            self.resolve()

    def test_expired_key_is_rejected(self) -> None:
        self.write_registry([{**self.entry, "not_after": "2026-11-28T11:59:59Z"}])
        with self.assertRaisesRegex(TrustRegistryError, "signing_key_outside_validity_window"):
            self.resolve()

    def test_not_yet_valid_key_is_rejected(self) -> None:
        self.write_registry([{**self.entry, "not_before": "2026-11-28T12:00:01Z"}])
        with self.assertRaisesRegex(TrustRegistryError, "signing_key_outside_validity_window"):
            self.resolve()

    def test_wrong_fingerprint_is_rejected(self) -> None:
        self.write_registry([{**self.entry, "public_key_sha256": "0" * 64}])
        with self.assertRaisesRegex(TrustRegistryError, "trusted_public_key_fingerprint_mismatch"):
            self.resolve()

    def test_unauthorized_producer_is_rejected(self) -> None:
        with self.assertRaisesRegex(TrustRegistryError, "producer_not_authorized_for_key"):
            self.resolve(producer="devops-vps")

    def test_unauthorized_artifact_type_is_rejected(self) -> None:
        with self.assertRaisesRegex(TrustRegistryError, "artifact_type_not_authorized_for_key"):
            self.resolve(artifact="deployment.change")

    def test_duplicate_public_key_fingerprint_under_another_key_id_is_rejected(self) -> None:
        alias = {**self.entry, "key_id": "alternate-runtime-signing-key"}
        self.write_registry([self.entry, alias])
        with self.assertRaisesRegex(
            TrustRegistryError, "registered_public_key_fingerprint_reused"
        ):
            self.resolve()

    def test_duplicate_key_id_is_rejected(self) -> None:
        self.write_registry([self.entry, self.entry])
        with self.assertRaisesRegex(TrustRegistryError, "key_id_missing_or_duplicated"):
            self.resolve()

    def test_path_traversal_is_rejected(self) -> None:
        self.write_registry([{**self.entry, "public_key_file": "../private.pem"}])
        with self.assertRaisesRegex(TrustRegistryError, "public_key_path_must_be_relative"):
            self.resolve()

    def test_public_key_file_and_parent_symlinks_are_rejected(self) -> None:
        outside = self.root / "outside"
        outside.mkdir()
        outside_key = outside / "approved.pub"
        outside_key.write_bytes(self.public_key.read_bytes())

        final_link = self.key_root / "approved-link.pub"
        nested_link = self.key_root / "nested"
        try:
            final_link.symlink_to(outside_key)
            nested_link.symlink_to(outside, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks are unavailable on this platform")

        cases = (
            ("approved-link.pub", "final key-file symlink"),
            ("nested/approved.pub", "intermediate directory symlink"),
        )
        for relative_path, description in cases:
            with self.subTest(path=description):
                self.write_registry([{
                    **self.entry, "public_key_file": relative_path,
                }])
                with self.assertRaisesRegex(
                    TrustRegistryError, "public_key_symlink_not_allowed"
                ):
                    self.resolve()

    def test_changed_public_key_is_rejected(self) -> None:
        other_private = self.root / "other-private.pem"
        other_public = self.key_root / "other.pub"
        subprocess.run(
            ["openssl", "genpkey", "-algorithm", "ED25519", "-out", str(other_private)],
            check=True, capture_output=True, timeout=15,
        )
        subprocess.run(
            ["openssl", "pkey", "-in", str(other_private), "-pubout", "-out", str(other_public)],
            check=True, capture_output=True, timeout=15,
        )
        other_public.replace(self.public_key)
        with self.assertRaisesRegex(TrustRegistryError, "trusted_public_key_fingerprint_mismatch"):
            self.resolve()


    def test_retired_key_is_rejected_for_current_verification(self) -> None:
        self.write_registry([{
            **self.entry, "status": "retired", "retired_at": "2026-10-01T00:00:00Z"
        }])
        with self.assertRaisesRegex(TrustRegistryError, "signing_key_not_active"):
            self.resolve()

    def test_retired_key_can_verify_signature_created_before_retirement(self) -> None:
        self.write_registry([{
            **self.entry, "status": "retired", "retired_at": "2026-10-01T00:00:00Z"
        }])
        result = self.resolve(
            verification_mode="historical", signed_at="2026-06-01T12:00:00Z"
        )
        self.assertEqual(result["status"], "retired")
        self.assertEqual(result["verification_mode"], "historical")

    def test_retired_key_cannot_verify_signature_created_after_retirement(self) -> None:
        self.write_registry([{
            **self.entry, "status": "retired", "retired_at": "2026-10-01T00:00:00Z"
        }])
        with self.assertRaisesRegex(
            TrustRegistryError, "historical_signature_after_key_retirement"
        ):
            self.resolve(
                verification_mode="historical", signed_at="2026-10-02T00:00:00Z"
            )

    def test_historical_signature_must_be_inside_key_validity_window(self) -> None:
        self.write_registry([{
            **self.entry, "status": "retired", "retired_at": "2026-10-01T00:00:00Z"
        }])
        with self.assertRaisesRegex(
            TrustRegistryError, "historical_signature_outside_key_validity"
        ):
            self.resolve(
                verification_mode="historical", signed_at="2025-12-31T23:59:59Z"
            )

    def test_revoked_key_is_rejected_even_for_historical_verification(self) -> None:
        self.write_registry([{
            **self.entry, "status": "revoked",
            "revoked_at": "2026-09-01T00:00:00Z",
            "revocation_reason": "suspected_compromise",
        }])
        with self.assertRaisesRegex(TrustRegistryError, "signing_key_revoked"):
            self.resolve(
                verification_mode="historical", signed_at="2026-06-01T12:00:00Z"
            )

    def test_retired_key_requires_retirement_timestamp_for_historical_use(self) -> None:
        self.write_registry([{**self.entry, "status": "retired"}])
        with self.assertRaisesRegex(TrustRegistryError, "invalid_retired_at"):
            self.resolve(
                verification_mode="historical", signed_at="2026-06-01T12:00:00Z"
            )

    def test_historical_mode_requires_signed_timestamp(self) -> None:
        self.write_registry([{
            **self.entry, "status": "retired", "retired_at": "2026-10-01T00:00:00Z"
        }])
        with self.assertRaisesRegex(TrustRegistryError, "invalid_signed_at"):
            self.resolve(verification_mode="historical")


    def test_historical_signature_from_future_is_rejected(self) -> None:
        with self.assertRaisesRegex(
            TrustRegistryError, "historical_signature_from_future"
        ):
            self.resolve(
                verification_mode="historical",
                signed_at="2026-11-28T12:00:01Z",
            )


    def test_duplicate_registry_object_key_is_rejected(self) -> None:
        self.registry_path.write_text(
            '{"registry_version":"1.0","registry_version":"1.0","keys":[]}',
            encoding="utf-8",
        )
        with self.assertRaisesRegex(
            TrustRegistryError, "trust_registry_unavailable_or_invalid_json"
        ):
            self.resolve()


    def test_non_string_verification_mode_is_rejected_without_crashing(self) -> None:
        for value in ([], {}):
            with self.subTest(value_type=type(value).__name__):
                with self.assertRaisesRegex(
                    TrustRegistryError, "invalid_verification_mode"
                ):
                    self.resolve(verification_mode=value)

    def test_non_string_key_status_is_rejected_for_historical_verification(self) -> None:
        for value in ([], {}):
            with self.subTest(value_type=type(value).__name__):
                self.write_registry([{**self.entry, "status": value}])
                with self.assertRaisesRegex(
                    TrustRegistryError, "invalid_signing_key_status"
                ):
                    self.resolve(
                        verification_mode="historical",
                        signed_at="2026-06-01T12:00:00Z",
                    )


if __name__ == "__main__":
    unittest.main()
