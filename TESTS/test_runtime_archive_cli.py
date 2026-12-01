from __future__ import annotations

import json
import tempfile
import unittest
import sys
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from runtime_archive_cli import (
    RuntimeArchiveCLIError,
    compute_trust_pins,
    export_from_request,
    load_trust_policy,
    main,
    _write_report,
)


class RuntimeArchiveCLITests(unittest.TestCase):
    def test_trust_config_resolves_paths_relative_to_config(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "anchor.pub").write_text("PUBLIC KEY FIXTURE", encoding="utf-8")
            (root / "tsa.pem").write_text("TSA CERTIFICATE FIXTURE", encoding="utf-8")
            config = root / "trust.json"
            config.write_text(json.dumps({
                "history_anchor_public_key": "anchor.pub",
                "history_anchor_key_id": "anchor-01",
                "expected_history_log_id": "history-01",
                "expected_archive_verification_policy_version": 2,
                "timestamp_ca_file": "tsa.pem",
            }), encoding="utf-8")
            policy = load_trust_policy(config)
            self.assertEqual(policy["history_anchor_public_key"], root / "anchor.pub")
            self.assertEqual(policy["timestamp_ca_file"], root / "tsa.pem")
            self.assertEqual(policy["expected_history_log_id"], "history-01")
            self.assertEqual(policy["expected_archive_verification_policy_version"], 2)
            self.assertTrue(policy["require_trusted_timestamps"])

    def test_trust_config_loads_expected_run_id(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "anchor.pub").write_text("PUBLIC KEY FIXTURE", encoding="utf-8")
            (root / "tsa.pem").write_text("TSA CERTIFICATE FIXTURE", encoding="utf-8")
            config = root / "trust.json"
            config.write_text(json.dumps({
                "history_anchor_public_key": "anchor.pub",
                "history_anchor_key_id": "anchor-01",
                "expected_history_log_id": "history-01",
                "expected_archive_verification_policy_version": 2,
                "timestamp_ca_file": "tsa.pem",
                "expected_run_id": "run-2026-001",
            }), encoding="utf-8")
            policy = load_trust_policy(config)
            self.assertEqual(policy["expected_run_id"], "run-2026-001")

    def test_trust_config_rejects_blank_expected_run_id(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "anchor.pub").write_text("PUBLIC KEY FIXTURE", encoding="utf-8")
            (root / "tsa.pem").write_text("TSA CERTIFICATE FIXTURE", encoding="utf-8")
            config = root / "trust.json"
            config.write_text(json.dumps({
                "history_anchor_public_key": "anchor.pub",
                "history_anchor_key_id": "anchor-01",
                "expected_history_log_id": "history-01",
                "expected_archive_verification_policy_version": 2,
                "timestamp_ca_file": "tsa.pem",
                "expected_run_id": " ",
            }), encoding="utf-8")
            with self.assertRaisesRegex(
                RuntimeArchiveCLIError, "trust_config_invalid_expected_run_id"
            ):
                load_trust_policy(config)

    def test_trust_config_loads_paired_tsa_crls_for_strict_revocation(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for name in ("anchor.pub", "tsa.pem", "historical.crl", "current.crl"):
                (root / name).write_text("PUBLIC TRUST MATERIAL", encoding="utf-8")
            config = root / "trust.json"
            config.write_text(json.dumps({
                "history_anchor_public_key": "anchor.pub",
                "history_anchor_key_id": "anchor-01",
                "expected_history_log_id": "history-01",
                "expected_archive_verification_policy_version": 2,
                "timestamp_ca_file": "tsa.pem",
                "historical_tsa_crl_file": "historical.crl",
                "current_tsa_crl_file": "current.crl",
                "require_tsa_revocation": True,
            }), encoding="utf-8")
            policy = load_trust_policy(config)
            self.assertTrue(policy["require_tsa_revocation"])
            self.assertEqual(policy["historical_tsa_crl_file"], root / "historical.crl")
            self.assertEqual(policy["current_tsa_crl_file"], root / "current.crl")

    def test_trust_config_requires_both_crls_when_revocation_is_required(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "anchor.pub").write_text("public", encoding="utf-8")
            (root / "tsa.pem").write_text("certificate", encoding="utf-8")
            config = root / "trust.json"
            config.write_text(json.dumps({
                "history_anchor_public_key": "anchor.pub",
                "history_anchor_key_id": "anchor",
                "expected_history_log_id": "history",
                "expected_archive_verification_policy_version": 2,
                "timestamp_ca_file": "tsa.pem",
                "require_tsa_revocation": True,
            }), encoding="utf-8")
            with self.assertRaisesRegex(
                RuntimeArchiveCLIError, "trust_config_tsa_revocation_crls_required"
            ):
                load_trust_policy(config)

    def test_trust_config_rejects_unknown_fields(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "anchor.pub").write_text("public", encoding="utf-8")
            (root / "tsa.pem").write_text("certificate", encoding="utf-8")
            config = root / "trust.json"
            config.write_text(json.dumps({
                "history_anchor_public_key": "anchor.pub",
                "history_anchor_key_id": "anchor",
                "expected_history_log_id": "history",
                "expected_archive_verification_policy_version": 2,
                "timestamp_ca_file": "tsa.pem",
                "trust_archive_key": True,
            }), encoding="utf-8")
            with self.assertRaisesRegex(RuntimeArchiveCLIError, "trust_config_unknown_fields"):
                load_trust_policy(config)

    def test_trust_config_rejects_oversized_config_and_key_files(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            config = root / "trust.json"
            with config.open("wb") as stream:
                stream.truncate(1024 * 1024 + 1)
            with self.assertRaisesRegex(
                RuntimeArchiveCLIError, "trust_config_file_unavailable"
            ):
                load_trust_policy(config)

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            anchor = root / "anchor.pub"
            with anchor.open("wb") as stream:
                stream.truncate(1024 * 1024 + 1)
            tsa = root / "tsa.pem"
            tsa.write_text("certificate", encoding="utf-8")
            config = root / "trust.json"
            config.write_text(json.dumps({
                "history_anchor_public_key": "anchor.pub",
                "history_anchor_key_id": "anchor",
                "expected_history_log_id": "history",
                "expected_archive_verification_policy_version": 2,
                "timestamp_ca_file": "tsa.pem",
            }), encoding="utf-8")
            with self.assertRaisesRegex(
                RuntimeArchiveCLIError,
                "history_anchor_public_key_file_unavailable_or_unsafe",
            ):
                load_trust_policy(config)

    def test_trust_config_rejects_symlink_config_file(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            target = root / "actual.json"
            target.write_text("{}", encoding="utf-8")
            config = root / "trust.json"
            config.symlink_to(target)
            with self.assertRaisesRegex(
                RuntimeArchiveCLIError, "trust_config_file_unavailable"
            ):
                load_trust_policy(config)

    def test_trust_config_rejects_private_key_material(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "anchor.pem").write_text(
                "-----BEGIN " + "PRIVATE KEY-----\\nsecret\\n", encoding="utf-8"
            )
            (root / "tsa.pem").write_text("certificate", encoding="utf-8")
            config = root / "trust.json"
            config.write_text(json.dumps({
                "history_anchor_public_key": "anchor.pem",
                "history_anchor_key_id": "anchor",
                "expected_history_log_id": "history",
                "expected_archive_verification_policy_version": 2,
                "timestamp_ca_file": "tsa.pem",
            }), encoding="utf-8")
            with self.assertRaisesRegex(
                RuntimeArchiveCLIError, "history_anchor_public_key_private_key_material"
            ):
                load_trust_policy(config)

    def test_trust_config_rejects_legacy_dsa_private_key_material(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "anchor.pem").write_text(
                "-----BEGIN DSA " + "PRIVATE KEY-----\nsecret\n", encoding="utf-8"
            )
            (root / "tsa.pem").write_text("certificate", encoding="utf-8")
            config = root / "trust.json"
            config.write_text(json.dumps({
                "history_anchor_public_key": "anchor.pem",
                "history_anchor_key_id": "anchor",
                "expected_history_log_id": "history",
                "expected_archive_verification_policy_version": 2,
                "timestamp_ca_file": "tsa.pem",
            }), encoding="utf-8")
            with self.assertRaisesRegex(
                RuntimeArchiveCLIError,
                "history_anchor_public_key_private_key_material_not_allowed",
            ):
                load_trust_policy(config)

    def test_compute_trust_pins_uses_raw_files_and_public_key_spki(self) -> None:
        import hashlib
        import subprocess

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            registry = root / "registry.json"
            tsa = root / "tsa.pem"
            private_key = root / "anchor-private.pem"
            public_key = root / "anchor-public.pem"
            registry.write_bytes(b'{"keys":[]}\\n')
            tsa.write_bytes(b"-----BEGIN CERTIFICATE-----\\nfixture\\n")
            subprocess.run(
                ["openssl", "genpkey", "-algorithm", "ED25519", "-out", str(private_key)],
                check=True, capture_output=True, timeout=15,
            )
            subprocess.run(
                ["openssl", "pkey", "-in", str(private_key), "-pubout", "-out", str(public_key)],
                check=True, capture_output=True, timeout=15,
            )
            der = subprocess.run(
                ["openssl", "pkey", "-pubin", "-in", str(public_key), "-outform", "DER"],
                check=True, capture_output=True, timeout=15,
            ).stdout
            pins = compute_trust_pins(registry, tsa, public_key)
            self.assertEqual(pins["registry_sha256"], hashlib.sha256(registry.read_bytes()).hexdigest())
            self.assertEqual(pins["timestamp_ca_sha256"], hashlib.sha256(tsa.read_bytes()).hexdigest())
            self.assertEqual(
                pins["history_anchor_public_key_spki_sha256"],
                hashlib.sha256(der).hexdigest(),
            )
            self.assertTrue(all(len(value) == 64 for value in pins.values()))

    def test_compute_trust_pins_rejects_symlink_inputs(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            actual = root / "actual.json"
            actual.write_text("{}", encoding="utf-8")
            registry = root / "registry.json"
            registry.symlink_to(actual)
            tsa = root / "tsa.pem"
            tsa.write_text("certificate", encoding="utf-8")
            anchor = root / "anchor.pub"
            anchor.write_text("public key", encoding="utf-8")
            with self.assertRaisesRegex(
                RuntimeArchiveCLIError, "registry_file_unavailable_or_unsafe"
            ):
                compute_trust_pins(registry, tsa, anchor)

    def test_compute_trust_pins_enforces_per_file_size_limit(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            registry = root / "registry.json"
            registry.write_bytes(b"x" * (16 * 1024 * 1024 + 1))
            tsa = root / "tsa.pem"
            tsa.write_text("certificate", encoding="utf-8")
            anchor = root / "anchor.pub"
            anchor.write_text("public key", encoding="utf-8")
            with self.assertRaisesRegex(
                RuntimeArchiveCLIError, "registry_file_unavailable_or_unsafe"
            ):
                compute_trust_pins(registry, tsa, anchor)

    def test_compute_trust_pins_rejects_private_history_anchor_key(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            registry = root / "registry.json"
            tsa = root / "tsa.pem"
            private_key = root / "anchor.pem"
            registry.write_text("{}", encoding="utf-8")
            tsa.write_text("certificate", encoding="utf-8")
            private_key.write_text(
                "-----BEGIN PRIVATE KEY-----\\nsecret\\n", encoding="utf-8"
            )
            with self.assertRaisesRegex(
                RuntimeArchiveCLIError, "history_anchor_public_key_private_key_material"
            ):
                compute_trust_pins(registry, tsa, private_key)

    def test_export_request_requires_exact_explicit_file_map_fields(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            request = root / "request.json"
            request.write_text(json.dumps({
                "source_root": ".",
                "destination": "archive",
                "metadata": {},
                "files": {},
                "discover_files": True,
            }), encoding="utf-8")
            with self.assertRaisesRegex(RuntimeArchiveCLIError, "export_request_unknown_fields"):
                export_from_request(request)

    def test_export_delegates_to_existing_explicit_allowlist_exporter(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            request = root / "request.json"
            request.write_text(json.dumps({
                "source_root": ".",
                "destination": "archive",
                "metadata": {"run_id": "fixture"},
                "files": {"a.txt": "a.txt"},
            }), encoding="utf-8")
            expected = {"status": "archive_integrity_verified"}
            with patch("runtime_archive_cli.create_cryptographic_runtime_archive", return_value=expected) as exporter:
                report = export_from_request(request)
            self.assertEqual(report, expected)
            self.assertEqual(exporter.call_args.args[0], root)
            self.assertEqual(exporter.call_args.args[1], root / "archive")
            self.assertEqual(exporter.call_args.args[3], {"a.txt": "a.txt"})

    def test_report_creation_rejects_symlink_race_without_overwriting_target(self) -> None:
        import os

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            output = root / "report.json"
            target = root / "protected.txt"
            target.write_text("keep this content", encoding="utf-8")
            original_open = os.open

            def create_symlink_then_open(path, flags, mode=0o777, *, dir_fd=None):
                if Path(path).name == output.name and dir_fd is not None:
                    output.symlink_to(target)
                return original_open(path, flags, mode, dir_fd=dir_fd)

            with patch("safe_archive_io.os.open", side_effect=create_symlink_then_open):
                with self.assertRaisesRegex(
                    RuntimeArchiveCLIError, "report_destination_already_exists"
                ):
                    _write_report({"status": "verified"}, output)
            self.assertEqual(target.read_text(encoding="utf-8"), "keep this content")
            self.assertTrue(output.is_symlink())

    def test_report_does_not_create_parent_through_symlink_ancestor(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            outside = root / "outside"
            outside.mkdir()
            alias = root / "alias"
            alias.symlink_to(outside, target_is_directory=True)
            output = alias / "new-parent" / "report.json"

            with self.assertRaisesRegex(
                RuntimeArchiveCLIError, "report_destination_unavailable_or_unsafe"
            ):
                _write_report({"status": "verified"}, output)

            self.assertFalse((outside / "new-parent").exists())
    def test_cli_returns_nonzero_for_invalid_trust_configuration(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            config = root / "trust.json"
            config.write_text("{}", encoding="utf-8")
            result = main([
                "verify", "--archive", str(root / "archive"),
                "--trust-config", str(config),
            ])
            self.assertEqual(result, 2)


    def test_trust_config_rejects_duplicate_json_fields(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            config = Path(temp) / "trust.json"
            config.write_text(
                '{"history_anchor_key_id":"anchor-a",'
                '"history_anchor_key_id":"anchor-b",'
                '"history_anchor_public_key":"anchor.pub",'
                '"timestamp_ca_file":"tsa.pem"}',
                encoding="utf-8",
            )
            with self.assertRaisesRegex(RuntimeArchiveCLIError, "trust_config_file_invalid_json"):
                load_trust_policy(config)


if __name__ == "__main__":
    unittest.main()
