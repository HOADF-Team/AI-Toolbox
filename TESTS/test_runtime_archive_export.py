from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from runtime_archive_export import (  # noqa: E402
    RuntimeArchiveExportError,
    create_cryptographic_runtime_archive,
)


class RuntimeArchiveExportTests(unittest.TestCase):
    def make_source(self, root: Path, *, private_evidence: bool = False):
        source = root / "source"
        source.mkdir()
        revision = "a" * 40
        values = {
            "workflow/contract.json": {
                "workflow_id": "export-test",
                "root_input_ref": "root",
                "stages": [{"id": "alpha", "skill_id": "alpha", "required_fields": ["decision"]}],
            },
            "workflow/stages/alpha.json": {
                "stage": "alpha",
                "skill_id": "alpha",
                "input_ref": "root",
                "output_ref": "out:alpha",
                "status": "completed",
                "decision": "synthetic-pass",
                "evidence": [{"location": "fixture:proof", "observation": "synthetic only"}],
                "artifact_provenance": {"producer": {"id": "alpha"}},
                "integrity_bundle": {
                    "statement": {
                        "execution_context": {
                            "run_id": "run-export-001",
                            "workflow_id": "export-test",
                            "stage_id": "alpha",
                            "skill_id": "alpha",
                            "input_ref": "root",
                            "issued_at": "2026-11-28T10:00:00Z",
                            "expires_at": "2026-11-28T10:05:00Z",
                        },
                        "evidence": [{
                            "ref": "proof",
                            "path": "proof.txt",
                            "sha256": "d" * 64,
                        }]
                    }
                },
            },
            "trust/registry.json": {
                "registry_version": "1.0",
                "keys": [{"key_id": "test-key", "public_key_file": "test.pub"}],
            },
            "trust/history.json": [],
            "trust/history-checkpoint.json": {"event_count": 0, "head_sha256": "0" * 64},
            "trust/history-anchor.json": {"anchor_version": "1.0"},
        }
        for relative, value in values.items():
            path = source / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(value), encoding="utf-8")
        byte_files = {
            "workflow/stages/alpha/timestamp.tsr": b"synthetic timestamp response",
            "workflow/stages/alpha/evidence/proof.txt": (
                b"-----BEGIN DSA " + b"PRIVATE KEY-----" if private_evidence else b"synthetic evidence"
            ),
            "trust/keys/test.pub": b"-----BEGIN PUBLIC KEY-----\nfixture\n",
            "trust/history-anchor.tsr": b"synthetic anchor timestamp",
        }
        for relative, data in byte_files.items():
            path = source / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        files = {
            relative: relative
            for relative in (*values.keys(), *byte_files.keys())
        }
        metadata = {
            "run_id": "run-export-001",
            "workflow_id": "export-test",
            "stage_ids": ["alpha"],
            "skill_ids": ["alpha"],
            "personal_ai_library_revision": revision,
            "ai_toolbox_revision": "b" * 40,
            "created_at": "2026-11-28T10:00:00Z",
            "run_status": "completed",
            "verification_policy": {"require_trusted_timestamp": True},
        }
        return source, files, metadata

    def test_version_2_export_rejects_missing_tsa_revocation_requirement(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source, files, metadata = self.make_source(root)
            metadata["verification_policy_version"] = 2
            with self.assertRaisesRegex(
                RuntimeArchiveExportError, "version_2_policy_requires_tsa_revocation"
            ):
                create_cryptographic_runtime_archive(
                    source, root / "archive", metadata, files
                )
            self.assertFalse((root / "archive").exists())

    def test_version_2_export_preserves_mandatory_tsa_revocation_policy(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source, files, metadata = self.make_source(root)
            metadata["verification_policy_version"] = 2
            metadata["verification_policy"]["require_tsa_revocation"] = True
            report = create_cryptographic_runtime_archive(
                source, root / "archive", metadata, files
            )
            archived_metadata = json.loads(
                (root / "archive" / "archive.json").read_text(encoding="utf-8")
            )
        self.assertEqual(report["status"], "archive_integrity_verified")
        self.assertEqual(archived_metadata["verification_policy_version"], 2)
        self.assertIs(
            archived_metadata["verification_policy"]["require_tsa_revocation"],
            True,
        )

    def test_export_preflight_enforces_directory_count_limit(self) -> None:
        import runtime_archive_export

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source, files, metadata = self.make_source(root)
            with patch("runtime_archive_export.MAX_ARCHIVE_DIRECTORIES", 1):
                with self.assertRaisesRegex(
                    RuntimeArchiveExportError, "export_directory_count_limit_exceeded"
                ):
                    create_cryptographic_runtime_archive(
                        source, root / "archive", metadata, files
                    )
            self.assertFalse((root / "archive").exists())

    def test_export_preflight_enforces_cumulative_read_budget(self) -> None:
        import runtime_archive_export

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source, files, metadata = self.make_source(root)
            with patch("runtime_archive_export.MAX_ARCHIVE_PREFLIGHT_READ_BYTES", 1):
                with self.assertRaisesRegex(
                    RuntimeArchiveExportError,
                    "export_preflight_read_budget_exceeded",
                ):
                    create_cryptographic_runtime_archive(
                        source, root / "archive", metadata, files
                    )
            self.assertFalse((root / "archive").exists())

    def test_export_rejects_excessive_stage_metadata_count(self) -> None:
        import runtime_archive_export

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source, files, metadata = self.make_source(root)
            metadata["stage_ids"] = [f"stage-{index}" for index in range(21)]
            metadata["skill_ids"] = list(metadata["stage_ids"])
            with patch("runtime_archive_export.MAX_ARCHIVE_FILES", 20):
                with self.assertRaisesRegex(
                    RuntimeArchiveExportError, "export_stage_count_limit_exceeded"
                ):
                    create_cryptographic_runtime_archive(
                        source, root / "archive", metadata, files
                    )
            self.assertFalse((root / "archive").exists())

    def test_export_rejects_excessive_contract_stage_count(self) -> None:
        import runtime_archive_export

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source, files, metadata = self.make_source(root)
            contract_path = source / "workflow/contract.json"
            contract = json.loads(contract_path.read_text(encoding="utf-8"))
            contract["stages"] = [
                {"id": f"stage-{index}", "skill_id": f"skill-{index}"}
                for index in range(21)
            ]
            contract_path.write_text(json.dumps(contract), encoding="utf-8")
            with patch("runtime_archive_export.MAX_ARCHIVE_FILES", 20):
                with self.assertRaisesRegex(
                    RuntimeArchiveExportError,
                    "export_contract_stage_count_limit_exceeded",
                ):
                    create_cryptographic_runtime_archive(
                        source, root / "archive", metadata, files
                    )
            self.assertFalse((root / "archive").exists())

    def test_export_preflight_enforces_file_count_limit(self) -> None:
        import runtime_archive_export

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source, files, metadata = self.make_source(root)
            with patch("runtime_archive_export.MAX_ARCHIVE_FILES", 2):
                with self.assertRaisesRegex(
                    RuntimeArchiveExportError, "export_file_count_limit_exceeded"
                ):
                    create_cryptographic_runtime_archive(
                        source, root / "archive", metadata, files
                    )
            self.assertFalse((root / "archive").exists())

    def test_export_preflight_enforces_aggregate_size_limit(self) -> None:
        import runtime_archive_export

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source, files, metadata = self.make_source(root)
            with patch("runtime_archive_export.MAX_ARCHIVE_TOTAL_BYTES", 1):
                with self.assertRaisesRegex(
                    RuntimeArchiveExportError, "export_total_size_limit_exceeded"
                ):
                    create_cryptographic_runtime_archive(
                        source, root / "archive", metadata, files
                    )
            self.assertFalse((root / "archive").exists())

    def test_export_rejects_missing_or_blank_run_id_before_processing(self) -> None:
        for invalid_run_id in ("", "   ", None, 123):
            with self.subTest(run_id=invalid_run_id), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                source, files, metadata = self.make_source(root)
                metadata["run_id"] = invalid_run_id
                with self.assertRaisesRegex(
                    RuntimeArchiveExportError, "export_run_id_required"
                ):
                    create_cryptographic_runtime_archive(
                        source, root / "archive", metadata, files
                    )

    def test_export_rejects_hard_linked_source_file(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source, files, metadata = self.make_source(root)
            contract = source / "workflow/contract.json"
            outside = root / "outside-contract.json"
            outside.write_bytes(contract.read_bytes())
            contract.unlink()
            try:
                os.link(outside, contract)
            except (OSError, NotImplementedError):
                self.skipTest("hard links are unavailable on this filesystem")

            with self.assertRaisesRegex(
                RuntimeArchiveExportError, "source_hard_link_not_allowed"
            ):
                create_cryptographic_runtime_archive(
                    source, root / "archive", metadata, files
                )
            self.assertFalse((root / "archive").exists())

    def test_complete_export_creates_verifier_compatible_package(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source, files, metadata = self.make_source(root)
            report = create_cryptographic_runtime_archive(
                source, root / "archive", metadata, files
            )
            self.assertEqual(report["status"], "archive_integrity_verified")
            self.assertEqual(report["verification_scope"], "file_integrity_only")
            self.assertTrue((root / "archive" / "workflow" / "contract.json").is_file())
            self.assertTrue((root / "archive" / "trust" / "history-anchor.tsr").is_file())

    def make_content_bound_source(self, root: Path, *, wrong_bytes: bool = False):
        import hashlib

        source, files, metadata = self.make_source(root)
        root_bytes = b"root input bytes"
        output_bytes = b"verified stage output"
        root_digest = hashlib.sha256(root_bytes).hexdigest()
        output_digest = hashlib.sha256(output_bytes).hexdigest()
        stage_path = source / "workflow/stages/alpha.json"
        stage = json.loads(stage_path.read_text(encoding="utf-8"))
        provenance = stage["artifact_provenance"]
        provenance.update({"envelope_version": "2.0", "content_binding_version": "1"})
        provenance["inputs"] = [{
            "ref": "root", "artifact_type": "workflow.stage_input",
            "content_binding": {
                "ref": "root", "sha256": root_digest,
                "size_bytes": len(root_bytes), "media_type": "application/octet-stream",
            },
        }]
        provenance["payload"] = {
            "output_ref": "out:alpha", "output_sha256": output_digest,
            "output_size_bytes": len(output_bytes),
            "output_media_type": "application/octet-stream",
        }
        stage_path.write_text(json.dumps(stage), encoding="utf-8")
        artifacts = {
            f"workflow/artifacts/{root_digest}": root_bytes,
            f"workflow/artifacts/{output_digest}": (b"wrong" if wrong_bytes else output_bytes),
        }
        for relative, data in artifacts.items():
            target = source / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            files[relative] = relative
        return source, files, metadata

    def test_content_bound_export_includes_and_verifies_bound_bytes(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source, files, metadata = self.make_content_bound_source(root)
            report = create_cryptographic_runtime_archive(source, root / "archive", metadata, files)
            self.assertEqual(report["status"], "archive_integrity_verified")
            self.assertTrue((root / "archive/workflow/artifacts").is_dir())

    def test_content_bound_export_rejects_artifact_digest_mismatch(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source, files, metadata = self.make_content_bound_source(root, wrong_bytes=True)
            with self.assertRaisesRegex(RuntimeArchiveExportError, "export_content_artifact_(size|digest)_mismatch"):
                create_cryptographic_runtime_archive(source, root / "archive", metadata, files)

    def test_export_rejects_private_key_material_in_archive_metadata(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source, files, metadata = self.make_source(root)
            metadata["host_note"] = (
                "-----BEGIN PRIVATE KEY-----\\nsecret\\n-----END PRIVATE KEY-----"
            )
            with self.assertRaisesRegex(
                RuntimeArchiveExportError,
                "export_packaged_private_key_material_not_allowed",
            ):
                create_cryptographic_runtime_archive(
                    source, root / "archive", metadata, files
                )
            self.assertFalse((root / "archive").exists())

    def test_export_failure_does_not_delete_replaced_destination(self) -> None:
        import runtime_archive_export
        from runtime_run_archive import RuntimeArchiveError

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source, files, metadata = self.make_source(root)
            destination = root / "archive"

            def publish_unrelated_directory_then_fail(
                source_root, archive_destination, archive_metadata, file_map,
                file_validator=None,
            ):
                archive_destination.mkdir()
                (archive_destination / "sentinel.txt").write_text(
                    "unrelated destination", encoding="utf-8"
                )
                raise RuntimeArchiveError(
                    "export_packaged_private_key_material_not_allowed"
                )

            with patch(
                "runtime_archive_export.create_runtime_archive",
                side_effect=publish_unrelated_directory_then_fail,
            ):
                with self.assertRaisesRegex(
                    RuntimeArchiveExportError,
                    "export_packaged_private_key_material_not_allowed",
                ):
                    create_cryptographic_runtime_archive(
                        source, destination, metadata, files
                    )
            self.assertEqual(
                (destination / "sentinel.txt").read_text(encoding="utf-8"),
                "unrelated destination",
            )

    def test_export_rejects_source_swap_between_precheck_and_packaging(self) -> None:
        import runtime_archive_export

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source, files, metadata = self.make_content_bound_source(root)
            stage = json.loads((source / "workflow/stages/alpha.json").read_text(encoding="utf-8"))
            output_digest = stage["artifact_provenance"]["payload"]["output_sha256"]
            original_packager = runtime_archive_export.create_runtime_archive

            def swap_then_package(
                source_root, destination, archive_metadata, file_map,
                file_validator=None,
            ):
                (source / f"workflow/artifacts/{output_digest}").write_bytes(b"raced substitution")
                return original_packager(
                    source_root, destination, archive_metadata, file_map,
                    file_validator=file_validator,
                )

            with patch("runtime_archive_export.create_runtime_archive", side_effect=swap_then_package):
                with self.assertRaisesRegex(RuntimeArchiveExportError, "export_packaged_content_artifact_mismatch"):
                    create_cryptographic_runtime_archive(source, root / "archive", metadata, files)
            self.assertFalse((root / "archive").exists())

    def test_export_rejects_non_content_bound_source_swap_before_packaging(self) -> None:
        import runtime_archive_export

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source, files, metadata = self.make_source(root)
            stage_path = source / "workflow/stages/alpha.json"
            original_packager = runtime_archive_export.create_runtime_archive

            def swap_stage_result_then_package(
                source_root, destination, archive_metadata, file_map,
                file_validator=None,
            ):
                stage = json.loads(stage_path.read_text(encoding="utf-8"))
                stage["decision"] = "attacker-substituted"
                stage_path.write_text(json.dumps(stage), encoding="utf-8")
                return original_packager(
                    source_root, destination, archive_metadata, file_map,
                    file_validator=file_validator,
                )

            with patch(
                "runtime_archive_export.create_runtime_archive",
                side_effect=swap_stage_result_then_package,
            ):
                with self.assertRaisesRegex(
                    RuntimeArchiveExportError,
                    "export_packaged_source_changed",
                ):
                    create_cryptographic_runtime_archive(
                        source, root / "archive", metadata, files
                    )
            self.assertFalse((root / "archive").exists())

    def test_missing_stage_timestamp_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source, files, metadata = self.make_source(root)
            files.pop("workflow/stages/alpha/timestamp.tsr")
            with self.assertRaisesRegex(RuntimeArchiveExportError, "export_required_files_missing"):
                create_cryptographic_runtime_archive(
                    source, root / "archive", metadata, files
                )

    def test_export_rejects_source_symlink_swap_during_preflight(self) -> None:
        import safe_archive_io

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source, files, metadata = self.make_source(root)
            evidence = source / "workflow/stages/alpha/evidence/proof.txt"
            outside = root / "outside.txt"
            outside.write_text("outside content", encoding="utf-8")
            original_read = safe_archive_io.read_regular_file

            def swap_then_read(read_root: Path, relative: str, *, max_bytes: int = 64 * 1024 * 1024, require_single_link: bool = False) -> bytes:
                if relative == "workflow/stages/alpha/evidence/proof.txt":
                    evidence.unlink()
                    evidence.symlink_to(outside)
                return original_read(read_root, relative, max_bytes=max_bytes, require_single_link=require_single_link)

            with patch("runtime_archive_export.read_regular_file", side_effect=swap_then_read):
                with self.assertRaisesRegex(
                    RuntimeArchiveExportError, "source_file_unavailable_or_unsafe"
                ):
                    create_cryptographic_runtime_archive(
                        source, root / "archive", metadata, files
                    )
            self.assertFalse((root / "archive").exists())

    def test_export_preflight_enforces_per_file_size_limit(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source, files, metadata = self.make_source(root)
            evidence = source / "workflow/stages/alpha/evidence/proof.txt"
            with evidence.open("wb") as stream:
                stream.truncate(64 * 1024 * 1024 + 1)
            with self.assertRaisesRegex(
                RuntimeArchiveExportError, "source_file_unavailable_or_unsafe"
            ):
                create_cryptographic_runtime_archive(
                    source, root / "archive", metadata, files
                )
            self.assertFalse((root / "archive").exists())

    def test_private_key_material_is_never_exported(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source, files, metadata = self.make_source(root, private_evidence=True)
            with self.assertRaisesRegex(RuntimeArchiveExportError, "private_key_material_not_allowed"):
                create_cryptographic_runtime_archive(
                    source, root / "archive", metadata, files
                )

    def test_unlisted_extra_files_are_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source, files, metadata = self.make_source(root)
            extra = source / "extra.txt"
            extra.write_text("not in archive schema", encoding="utf-8")
            files["extra.txt"] = "extra.txt"
            with self.assertRaisesRegex(RuntimeArchiveExportError, "export_unexpected_files"):
                create_cryptographic_runtime_archive(
                    source, root / "archive", metadata, files
                )

    def test_non_timestamp_policy_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source, files, metadata = self.make_source(root)
            metadata["verification_policy"]["require_trusted_timestamp"] = False
            with self.assertRaisesRegex(
                RuntimeArchiveExportError, "cryptographic_archive_requires_trusted_timestamps"
            ):
                create_cryptographic_runtime_archive(
                    source, root / "archive", metadata, files
                )


    def test_export_preflight_rejects_symlink_swap_before_json_read(self) -> None:
        import safe_archive_io

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source, files, metadata = self.make_source(root)
            contract = source / "workflow/contract.json"
            outside = root / "outside.json"
            outside.write_text(contract.read_text(encoding="utf-8"), encoding="utf-8")
            original_read = safe_archive_io.read_regular_file

            def swap_then_read(read_root: Path, relative: str, *, max_bytes: int = 64 * 1024 * 1024, require_single_link: bool = False) -> bytes:
                if relative == "workflow/contract.json":
                    contract.unlink()
                    contract.symlink_to(outside)
                return original_read(read_root, relative, max_bytes=max_bytes, require_single_link=require_single_link)

            with patch("runtime_archive_export.read_regular_file", side_effect=swap_then_read):
                with self.assertRaisesRegex(
                    RuntimeArchiveExportError, "source_file_unavailable_or_unsafe"
                ):
                    create_cryptographic_runtime_archive(
                        source, root / "archive", metadata, files
                    )
            self.assertFalse((root / "archive").exists())

    def test_export_rejects_duplicate_keys_in_source_contract(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source, files, metadata = self.make_source(root)
            contract = source / "workflow/contract.json"
            contract.write_text(
                '{"workflow_id":"export-test","workflow_id":"export-test",'
                '"root_input_ref":"root","stages":[{"id":"alpha","skill_id":"alpha",'
                '"required_fields":["decision"]}]}',
                encoding="utf-8",
            )
            with self.assertRaisesRegex(RuntimeArchiveExportError, "invalid_export_json:workflow/contract.json"):
                create_cryptographic_runtime_archive(source, root / "archive", metadata, files)


    def test_export_rejects_private_key_swapped_in_after_preflight(self) -> None:
        import runtime_archive_export

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source, files, metadata = self.make_source(root)
            original_packager = runtime_archive_export.create_runtime_archive

            def swap_private_key_then_package(
                source_root, destination, archive_metadata, file_map,
                file_validator=None,
            ):
                evidence = source / "workflow/stages/alpha/evidence/proof.txt"
                evidence.write_bytes(b"-----BEGIN PRIVATE KEY-----\\nsecret\\n")
                return original_packager(
                    source_root, destination, archive_metadata, file_map,
                    file_validator=file_validator,
                )

            with patch(
                "runtime_archive_export.create_runtime_archive",
                side_effect=swap_private_key_then_package,
            ):
                with self.assertRaisesRegex(
                    RuntimeArchiveExportError,
                    "export_packaged_private_key_material_not_allowed",
                ):
                    create_cryptographic_runtime_archive(
                        source, root / "archive", metadata, files
                    )
            self.assertFalse((root / "archive").exists())

if __name__ == "__main__":
    unittest.main()
