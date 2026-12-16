from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from runtime_archive_verification import (  # noqa: E402
    RuntimeArchiveVerificationError,
    _file_sha256,
    _read_registry_snapshot,
    verify_runtime_archive_cryptographically,
)
from runtime_run_archive import create_runtime_archive  # noqa: E402


class RuntimeArchiveCryptographicVerificationTests(unittest.TestCase):
    def make_archive(
        self, root: Path, *, bad_context: bool = False,
        duplicate_artifact_id: bool = False, stage_count: int = 1,
    ) -> tuple[Path, Path, Path]:
        source = root / "source"
        source.mkdir()
        (source / "trust" / "keys").mkdir(parents=True)
        (source / "trust").mkdir(exist_ok=True)
        stage_names = (
            ["alpha", "beta"]
            if duplicate_artifact_id
            else ["alpha", "beta", "gamma", "delta"][:stage_count]
        )
        contract = {
            "workflow_id": "archive-test",
            "root_input_ref": "root",
            "stages": [
                {"id": stage_id, "skill_id": stage_id, "required_fields": ["decision"]}
                for stage_id in stage_names
            ],
        }
        revision = "a" * 40
        stage_ids = [stage["id"] for stage in contract["stages"]]
        files = {
            "workflow/contract.json": "workflow/contract.json",
            "trust/registry.json": "trust/registry.json",
            "trust/history.json": "trust/history.json",
            "trust/history-checkpoint.json": "trust/history-checkpoint.json",
            "trust/history-anchor.json": "trust/history-anchor.json",
            "trust/keys/test.pub": "trust/keys/test.pub",
            "trust/history-anchor.tsr": "trust/history-anchor.tsr",
        }
        source_files = {
            "workflow/contract.json": contract,
            "trust/registry.json": {"registry_version": "1.0", "keys": [{"public_key_file": "test.pub"}]},
            "trust/history.json": [],
            "trust/history-checkpoint.json": {"event_count": 0, "head_sha256": "0" * 64},
            "trust/history-anchor.json": {"anchor_version": "1.0", "signature": "fixture"},
        }
        for index, stage_id in enumerate(stage_ids):
            input_ref = "root" if index == 0 else f"out:{stage_ids[index - 1]}"
            output_ref = f"out:{stage_id}"
            evidence_dir = source / "workflow" / "stages" / stage_id / "evidence"
            evidence_dir.mkdir(parents=True)
            (evidence_dir / "proof.txt").write_text("synthetic evidence\\n", encoding="utf-8")
            artifact_id = "artifact.alpha.result" if duplicate_artifact_id else f"artifact.{stage_id}.result"
            result = {
                "stage": stage_id,
                "skill_id": stage_id,
                "input_ref": input_ref,
                "output_ref": output_ref,
                "status": "completed",
                "decision": "synthetic-pass",
                "evidence": [{"location": "fixture:proof", "observation": "synthetic only"}],
                "artifact_provenance": {
                    "artifact_id": artifact_id,
                    "producer": {"id": stage_id, "revision": revision},
                    "source": {"revision": revision},
                    "inputs": [{"ref": input_ref, "artifact_type": "workflow.stage_input"}],
                    "payload": {
                        "stage": stage_id,
                        "skill_id": stage_id,
                        "output_ref": output_ref,
                        "stage_result_sha256": "b" * 64,
                    },
                },
                "integrity_bundle": {
                    "key_id": "test-key",
                    "statement": {
                        "evidence": [{"path": "proof.txt"}],
                        "execution_context": {
                            "run_id": "run-001",
                            "workflow_id": "archive-test",
                            "stage_id": stage_id,
                            "skill_id": stage_id,
                            "input_ref": ("wrong" if bad_context else input_ref),
                            "issued_at": "2026-11-28T10:00:00Z",
                            "expires_at": "2026-11-28T10:05:00Z",
                        },
                    },
                },
            }
            stage_path = f"workflow/stages/{stage_id}.json"
            source_files[stage_path] = result
            files[stage_path] = stage_path
            evidence_path = f"workflow/stages/{stage_id}/evidence/proof.txt"
            files[evidence_path] = evidence_path
            timestamp_path = f"workflow/stages/{stage_id}/timestamp.tsr"
            files[timestamp_path] = timestamp_path
        for relative, value in source_files.items():
            path = source / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(value), encoding="utf-8")
        for relative in (
            "trust/keys/test.pub",
            "trust/history-anchor.tsr",
            *[f"workflow/stages/{stage_id}/timestamp.tsr" for stage_id in stage_ids],
        ):
            path = source / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"synthetic fixture bytes")
        registry_key = root / "history-anchor.pub"
        registry_key.write_text("external public trust anchor fixture", encoding="utf-8")
        tsa_ca = root / "tsa-ca.pem"
        tsa_ca.write_text("external TSA trust root fixture", encoding="utf-8")

        archive = root / "archive"
        create_runtime_archive(
            source,
            archive,
            {
                "run_id": "run-001",
                "workflow_id": "archive-test",
                "stage_ids": stage_ids,
                "skill_ids": stage_ids,
                "personal_ai_library_revision": revision,
                "ai_toolbox_revision": "c" * 40,
                "created_at": "2026-11-28T10:06:00Z",
                "run_status": "completed",
                "verification_policy": {"require_trusted_timestamp": True},
            },
            files,
        )
        return archive, registry_key, tsa_ca

    def verify_with_fixtures(
        self, archive: Path, anchor_key: Path, tsa_ca: Path,
        *, expected_run_id: str | None = None,
        policy_overrides: dict | None = None,
    ):
        checkpoint = {"event_count": 0, "head_sha256": "0" * 64}
        policy = {
            "history_anchor_public_key": anchor_key,
            "history_anchor_key_id": "external-anchor",
            "expected_history_log_id": "security-key-lifecycle",
            "expected_archive_verification_policy_version": 1,
            "timestamp_ca_file": tsa_ca,
            "require_trusted_timestamps": True,
        }
        if expected_run_id is not None:
            policy["expected_run_id"] = expected_run_id
        policy.update(policy_overrides or {})
        with (
            patch(
                "runtime_archive_verification.verify_history_anchor",
                return_value={
                    "status": "signed_checkpoint_verified",
                    "checkpoint": checkpoint,
                    "timestamp": {"status": "verified"},
                },
            ) as anchor_verifier,
            patch(
                "runtime_archive_verification.verify_archived_bundle",
                return_value={
                    "status": "archived_verified",
                    "trusted_timestamp": {"status": "verified"},
                },
            ) as stage_verifier,
            patch(
                "runtime_archive_verification.validate_provenance_envelope",
                return_value={"status": "passed", "errors": []},
            ),
            patch("runtime_archive_verification.stage_result_sha256", return_value="b" * 64),
        ):
            report = verify_runtime_archive_cryptographically(archive, policy)
        return report, anchor_verifier, stage_verifier

    def rewrite_archive_json(self, archive: Path, relative: str, raw_json: str) -> None:
        import hashlib

        target = archive / relative
        target.write_text(raw_json, encoding="utf-8")
        manifest_path = archive / "MANIFEST.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        entry = next(item for item in manifest["entries"] if item["path"] == relative)
        data = target.read_bytes()
        entry["size"] = len(data)
        entry["sha256"] = hashlib.sha256(data).hexdigest()
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    def assert_duplicate_archive_json_rejected(
        self, archive: Path, anchor_key: Path, tsa_ca: Path, relative: str, raw_json: str
    ) -> None:
        self.rewrite_archive_json(archive, relative, raw_json)
        with self.assertRaisesRegex(
            RuntimeArchiveVerificationError, f"invalid_archive_json:{relative}"
        ):
            self.verify_with_fixtures(archive, anchor_key, tsa_ca)

    def add_archive_bytes(self, archive: Path, relative: str, data: bytes) -> None:
        import hashlib

        target = archive / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        manifest_path = archive / "MANIFEST.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["entries"].append({
            "path": relative, "size": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
            "media_type": "application/octet-stream",
        })
        manifest["entries"].sort(key=lambda item: item["path"])
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    def make_content_bound_archive(self, root: Path):
        import hashlib

        archive, anchor_key, tsa_ca = self.make_archive(root)
        root_bytes = b"root input bytes"
        output_bytes = b"verified stage output"
        root_digest = hashlib.sha256(root_bytes).hexdigest()
        output_digest = hashlib.sha256(output_bytes).hexdigest()
        stage_path = archive / "workflow/stages/alpha.json"
        stage = json.loads(stage_path.read_text(encoding="utf-8"))
        provenance = stage["artifact_provenance"]
        provenance["envelope_version"] = "2.0"
        provenance["content_binding_version"] = "1"
        provenance["inputs"][0]["content_binding"] = {
            "ref": "root", "sha256": root_digest,
            "size_bytes": len(root_bytes), "media_type": "application/octet-stream",
        }
        provenance["payload"].update({
            "output_sha256": output_digest,
            "output_size_bytes": len(output_bytes),
            "output_media_type": "application/octet-stream",
        })
        self.rewrite_archive_json(archive, "workflow/stages/alpha.json", json.dumps(stage))
        self.add_archive_bytes(archive, f"workflow/artifacts/{root_digest}", root_bytes)
        self.add_archive_bytes(archive, f"workflow/artifacts/{output_digest}", output_bytes)
        return archive, anchor_key, tsa_ca, output_digest

    def test_package_history_is_verified_and_each_stage_requires_history(self) -> None:
        import runtime_archive_verification

        with tempfile.TemporaryDirectory() as temp:
            archive, anchor_key, tsa_ca = self.make_archive(
                Path(temp), stage_count=3
            )
            with patch(
                "runtime_archive_verification.verify_registry_history",
                wraps=runtime_archive_verification.verify_registry_history,
            ) as package_history_verifier:
                _, _, stage_verifier = self.verify_with_fixtures(
                    archive, anchor_key, tsa_ca
                )
        self.assertEqual(package_history_verifier.call_count, 1)
        self.assertEqual(len(stage_verifier.call_args_list), 3)
        self.assertTrue(all(
            call.kwargs["require_history"] is True
            for call in stage_verifier.call_args_list
        ))
        self.assertTrue(all(
            call.kwargs["history_records"] == []
            and call.kwargs["history_checkpoint"] == {
                "event_count": 0, "head_sha256": "0" * 64
            }
            for call in stage_verifier.call_args_list
        ))
        self.assertTrue(all(
            "_resolution_cache" not in call.kwargs
            for call in stage_verifier.call_args_list
        ))
        tsa_snapshots = [
            call.kwargs["_tsa_trust_snapshot"]
            for call in stage_verifier.call_args_list
        ]
        self.assertIs(tsa_snapshots[0], tsa_snapshots[1])
        self.assertIs(tsa_snapshots[1], tsa_snapshots[2])

    def test_archive_policy_v2_enforces_timestamps_and_tsa_revocation_against_host_downgrade(self) -> None:
        import hashlib

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            archive, anchor_key, tsa_ca = self.make_archive(root)
            metadata = json.loads((archive / "archive.json").read_text(encoding="utf-8"))
            metadata["verification_policy_version"] = 2
            metadata["verification_policy"] = {
                "require_trusted_timestamp": True,
                "require_tsa_revocation": True,
            }
            self.rewrite_archive_json(archive, "archive.json", json.dumps(metadata))

            historical_crl = root / "historical.crl"
            current_crl = root / "current.crl"
            historical_crl.write_bytes(b"historical CRL fixture")
            current_crl.write_bytes(b"current CRL fixture")
            policy_overrides = {
                "expected_archive_verification_policy_version": 2,
                # Version 2 must not let host settings weaken archive requirements.
                "require_trusted_timestamps": False,
                "require_tsa_revocation": False,
                "historical_tsa_crl_file": historical_crl,
                "current_tsa_crl_file": current_crl,
                "timestamp_ca_sha256": hashlib.sha256(tsa_ca.read_bytes()).hexdigest(),
                "history_anchor_public_key_spki_sha256": "d" * 64,
                "registry_sha256": hashlib.sha256(
                    (archive / "trust/registry.json").read_bytes()
                ).hexdigest(),
            }
            with patch(
                "runtime_archive_verification._public_key_spki_sha256",
                return_value="d" * 64,
            ):
                report, anchor_verifier, stage_verifier = self.verify_with_fixtures(
                    archive, anchor_key, tsa_ca, policy_overrides=policy_overrides
                )

        self.assertEqual(report["status"], "runtime_archive_cryptographically_verified")
        self.assertTrue(anchor_verifier.call_args.kwargs["require_tsa_revocation"])
        self.assertIsNotNone(anchor_verifier.call_args.kwargs["historical_tsa_crl_file"])
        self.assertIsNotNone(anchor_verifier.call_args.kwargs["current_tsa_crl_file"])
        self.assertEqual(stage_verifier.call_count, 1)
        self.assertTrue(all(
            call.kwargs["require_trusted_timestamp"] is True
            and call.kwargs["require_tsa_revocation"] is True
            and call.kwargs["historical_tsa_crl_file"] is not None
            and call.kwargs["current_tsa_crl_file"] is not None
            for call in stage_verifier.call_args_list
        ))

    def test_archive_policy_v2_rejects_missing_tsa_revocation_requirement(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            archive, anchor_key, tsa_ca = self.make_archive(root)
            metadata = json.loads((archive / "archive.json").read_text(encoding="utf-8"))
            metadata["verification_policy_version"] = 2
            metadata["verification_policy"] = {"require_trusted_timestamp": True}
            self.rewrite_archive_json(archive, "archive.json", json.dumps(metadata))
            with self.assertRaisesRegex(
                RuntimeArchiveVerificationError, "archive_version_2_policy_invalid"
            ):
                self.verify_with_fixtures(
                    archive,
                    anchor_key,
                    tsa_ca,
                    policy_overrides={"expected_archive_verification_policy_version": 2},
                )

    def test_content_bound_archive_verifies_exact_root_and_output_bytes_offline(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            archive, anchor_key, tsa_ca, _ = self.make_content_bound_archive(Path(temp))
            report, _, _ = self.verify_with_fixtures(archive, anchor_key, tsa_ca)
        self.assertEqual(report["status"], "runtime_archive_cryptographically_verified")

    def test_content_bound_artifacts_are_not_reopened_after_manifest_verification(self) -> None:
        import runtime_archive_verification

        with tempfile.TemporaryDirectory() as temp:
            archive, anchor_key, tsa_ca, _ = self.make_content_bound_archive(Path(temp))
            original_read = runtime_archive_verification.read_regular_file
            artifact_reads: list[str] = []

            def track_read(root: Path, relative: str, *, max_bytes: int = 64 * 1024 * 1024, require_single_link: bool = False) -> bytes:
                if relative.startswith("workflow/artifacts/"):
                    artifact_reads.append(relative)
                return original_read(root, relative, max_bytes=max_bytes, require_single_link=require_single_link)

            with patch(
                "runtime_archive_verification.read_regular_file",
                side_effect=track_read,
            ):
                report, _, _ = self.verify_with_fixtures(
                    archive, anchor_key, tsa_ca
                )
        self.assertEqual(report["status"], "runtime_archive_cryptographically_verified")
        self.assertEqual(artifact_reads, [])

    def test_content_bound_archive_rejects_bytes_changed_with_rewritten_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            archive, anchor_key, tsa_ca, output_digest = self.make_content_bound_archive(Path(temp))
            target = archive / f"workflow/artifacts/{output_digest}"
            target.write_bytes(b"substituted bytes")
            import hashlib
            manifest_path = archive / "MANIFEST.json"
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            entry = next(item for item in manifest["entries"] if item["path"] == f"workflow/artifacts/{output_digest}")
            changed = target.read_bytes()
            entry["size"] = len(changed)
            entry["sha256"] = hashlib.sha256(changed).hexdigest()
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            with self.assertRaisesRegex(RuntimeArchiveVerificationError, "stage_content_size_mismatch:alpha|stage_content_digest_mismatch:alpha"):
                self.verify_with_fixtures(archive, anchor_key, tsa_ca)

    def test_unpinned_ai_toolbox_revision_can_be_rewritten_without_invalidating_stage_signatures(self) -> None:
        import hashlib

        with tempfile.TemporaryDirectory() as temp:
            archive, anchor_key, tsa_ca = self.make_archive(Path(temp))
            metadata_path = archive / "archive.json"
            metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
            metadata["ai_toolbox_revision"] = "d" * 40
            metadata_path.write_text(json.dumps(metadata), encoding="utf-8")

            manifest_path = archive / "MANIFEST.json"
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            entry = next(item for item in manifest["entries"] if item["path"] == "archive.json")
            metadata_bytes = metadata_path.read_bytes()
            entry["size"] = len(metadata_bytes)
            entry["sha256"] = hashlib.sha256(metadata_bytes).hexdigest()
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

            report, _, _ = self.verify_with_fixtures(archive, anchor_key, tsa_ca)

        self.assertEqual(report["status"], "runtime_archive_cryptographically_verified")
        self.assertEqual(metadata["ai_toolbox_revision"], "d" * 40)

    def test_host_pinned_ai_toolbox_revision_must_match_archive_metadata(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            archive, anchor_key, tsa_ca = self.make_archive(Path(temp))
            report, _, _ = self.verify_with_fixtures(
                archive, anchor_key, tsa_ca,
                policy_overrides={"expected_ai_toolbox_revision": "c" * 40},
            )
        self.assertEqual(
            report["ai_toolbox_revision_verification"]["status"],
            "host_expected_revision_matched",
        )
        self.assertEqual(
            report["ai_toolbox_revision_verification"]["execution_provenance"],
            "not_independently_attested",
        )

    def test_host_pinned_ai_toolbox_revision_rejects_mismatch(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            archive, anchor_key, tsa_ca = self.make_archive(Path(temp))
            with self.assertRaisesRegex(
                RuntimeArchiveVerificationError,
                "archive_ai_toolbox_revision_mismatch",
            ):
                self.verify_with_fixtures(
                    archive, anchor_key, tsa_ca,
                    policy_overrides={"expected_ai_toolbox_revision": "d" * 40},
                )

    def test_host_pinned_ai_toolbox_revision_requires_full_git_sha(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            archive, anchor_key, tsa_ca = self.make_archive(Path(temp))
            with self.assertRaisesRegex(
                RuntimeArchiveVerificationError,
                "expected_ai_toolbox_revision_policy_invalid",
            ):
                self.verify_with_fixtures(
                    archive, anchor_key, tsa_ca,
                    policy_overrides={"expected_ai_toolbox_revision": "main"},
                )

    def test_report_discloses_unpinned_ai_toolbox_revision_boundary(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            archive, anchor_key, tsa_ca = self.make_archive(Path(temp))
            report, _, _ = self.verify_with_fixtures(archive, anchor_key, tsa_ca)
        self.assertTrue(any(
            "ai_toolbox_revision" in limitation
            and "not bound to the signed stage execution context" in limitation
            for limitation in report["limitations"]
        ))

    def test_report_discloses_host_approval_evidence_boundary(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            archive, anchor_key, tsa_ca = self.make_archive(Path(temp))
            report, _, _ = self.verify_with_fixtures(archive, anchor_key, tsa_ca)
        self.assertTrue(any(
            "host approval records are not archived or independently authenticated"
            in limitation
            for limitation in report["limitations"]
        ))

    def test_host_expected_run_id_accepts_matching_archive(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            archive, anchor_key, tsa_ca = self.make_archive(Path(temp))
            report, _, _ = self.verify_with_fixtures(
                archive, anchor_key, tsa_ca, expected_run_id="run-001"
            )
        self.assertEqual(report["run_id"], "run-001")
        self.assertEqual(
            report["run_identity_verification"],
            {
                "status": "host_expected_run_id_matched",
                "archive_run_id": "run-001",
                "host_expected_run_id": "run-001",
                "global_replay_prevention": "not_provided",
            },
        )

    def test_host_expected_run_id_rejects_replayed_or_wrong_run_archive(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            archive, anchor_key, tsa_ca = self.make_archive(Path(temp))
            with self.assertRaisesRegex(
                RuntimeArchiveVerificationError, "archive_run_id_mismatch"
            ):
                self.verify_with_fixtures(
                    archive, anchor_key, tsa_ca, expected_run_id="expected-new-run"
                )

    def test_host_expected_run_id_must_be_nonempty(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            archive, anchor_key, tsa_ca = self.make_archive(Path(temp))
            with self.assertRaisesRegex(
                RuntimeArchiveVerificationError, "expected_run_id_policy_invalid"
            ):
                verify_runtime_archive_cryptographically(
                    archive,
                    {
                        "history_anchor_public_key": anchor_key,
                        "history_anchor_key_id": "external-anchor",
                        "expected_history_log_id": "security-key-lifecycle",
                        "expected_archive_verification_policy_version": 1,
                        "timestamp_ca_file": tsa_ca,
                        "expected_run_id": " ",
                    },
                )

    def test_verifier_rejects_excessive_stage_count_before_stage_processing(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            archive, anchor_key, tsa_ca = self.make_archive(Path(temp))
            with patch("runtime_archive_verification.MAX_ARCHIVE_FILES", 0):
                with self.assertRaisesRegex(
                    RuntimeArchiveVerificationError, "archive_stage_count_limit_exceeded"
                ):
                    self.verify_with_fixtures(archive, anchor_key, tsa_ca)

    def test_verifier_rejects_excessive_history_event_count_early(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            archive, anchor_key, tsa_ca = self.make_archive(Path(temp))
            self.rewrite_archive_json(archive, "trust/history.json", "[{}, {}]")
            with patch("runtime_archive_verification.MAX_ARCHIVE_FILES", 1):
                with self.assertRaisesRegex(
                    RuntimeArchiveVerificationError,
                    "registry_history_event_count_limit_exceeded",
                ):
                    self.verify_with_fixtures(archive, anchor_key, tsa_ca)

    def test_verifier_rejects_excessive_registry_key_count_early(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            archive, anchor_key, tsa_ca = self.make_archive(Path(temp))
            registry_path = archive / "trust/registry.json"
            registry = json.loads(registry_path.read_text(encoding="utf-8"))
            registry["keys"].append({"public_key_file": "second.pub"})
            self.rewrite_archive_json(archive, "trust/registry.json", json.dumps(registry))
            with patch("runtime_archive_verification.MAX_ARCHIVE_FILES", 1):
                with self.assertRaisesRegex(
                    RuntimeArchiveVerificationError,
                    "trust_registry_key_count_limit_exceeded",
                ):
                    self.verify_with_fixtures(archive, anchor_key, tsa_ca)

    def test_verifier_rejects_excessive_evidence_count_before_path_processing(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            archive, anchor_key, tsa_ca = self.make_archive(Path(temp))
            stage_path = archive / "workflow/stages/alpha.json"
            stage = json.loads(stage_path.read_text(encoding="utf-8"))
            stage["integrity_bundle"]["statement"]["evidence"] = [
                {"path": f"proof-{index}.txt"} for index in range(11)
            ]
            self.rewrite_archive_json(
                archive, "workflow/stages/alpha.json", json.dumps(stage)
            )
            with patch("runtime_archive_verification.MAX_ARCHIVE_FILES", 10):
                with self.assertRaisesRegex(
                    RuntimeArchiveVerificationError,
                    "stage_evidence_count_limit_exceeded:alpha",
                ):
                    self.verify_with_fixtures(archive, anchor_key, tsa_ca)

    def test_verifier_rejects_excessive_provenance_evidence_refs_early(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            archive, anchor_key, tsa_ca = self.make_archive(Path(temp))
            stage_path = archive / "workflow/stages/alpha.json"
            stage = json.loads(stage_path.read_text(encoding="utf-8"))
            stage["artifact_provenance"]["evidence"] = [
                f"evidence.ref.{index}" for index in range(11)
            ]
            self.rewrite_archive_json(
                archive, "workflow/stages/alpha.json", json.dumps(stage)
            )
            with patch("runtime_archive_verification.MAX_ARCHIVE_FILES", 10):
                with self.assertRaisesRegex(
                    RuntimeArchiveVerificationError,
                    "stage_provenance_evidence_count_limit_exceeded:alpha",
                ):
                    self.verify_with_fixtures(archive, anchor_key, tsa_ca)

    def test_verifier_rejects_excessive_provenance_limitations_early(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            archive, anchor_key, tsa_ca = self.make_archive(Path(temp))
            stage_path = archive / "workflow/stages/alpha.json"
            stage = json.loads(stage_path.read_text(encoding="utf-8"))
            stage["artifact_provenance"]["verification"] = {
                "limitations": [f"limitation-{index}" for index in range(11)]
            }
            self.rewrite_archive_json(
                archive, "workflow/stages/alpha.json", json.dumps(stage)
            )
            with patch("runtime_archive_verification.MAX_ARCHIVE_FILES", 10):
                with self.assertRaisesRegex(
                    RuntimeArchiveVerificationError,
                    "stage_provenance_limitation_count_limit_exceeded:alpha",
                ):
                    self.verify_with_fixtures(archive, anchor_key, tsa_ca)

    def test_complete_archive_is_verified_with_external_trust_roots(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            archive, anchor_key, tsa_ca = self.make_archive(Path(temp))
            report, anchor_verifier, stage_verifier = self.verify_with_fixtures(
                archive, anchor_key, tsa_ca
            )
        self.assertEqual(report["status"], "runtime_archive_cryptographically_verified")
        self.assertEqual(report["verification_scope"], "offline_audit_only")
        self.assertEqual(
            report["run_identity_verification"]["status"],
            "archive_signed_context_only",
        )
        self.assertEqual(
            anchor_verifier.call_args.args[2].name,
            "history-anchor-public-key.pem",
        )
        self.assertEqual(stage_verifier.call_count, 1)
        self.assertTrue(report["limitations"])

    def test_duplicate_stage_artifact_id_is_rejected_offline(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            archive, anchor_key, tsa_ca = self.make_archive(
                Path(temp), duplicate_artifact_id=True
            )
            with self.assertRaisesRegex(
                RuntimeArchiveVerificationError, "duplicate_stage_artifact_id:beta"
            ):
                self.verify_with_fixtures(archive, anchor_key, tsa_ca)

    def test_unreferenced_file_cannot_be_authorized_by_rewriting_manifest(self) -> None:
        import hashlib

        with tempfile.TemporaryDirectory() as temp:
            archive, anchor_key, tsa_ca = self.make_archive(Path(temp))
            extra = archive / "unreferenced" / "payload.txt"
            extra.parent.mkdir()
            extra.write_text("not referenced by the runtime archive schema", encoding="utf-8")
            manifest_path = archive / "MANIFEST.json"
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            data = extra.read_bytes()
            manifest["entries"].append({
                "path": "unreferenced/payload.txt",
                "size": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
                "media_type": "application/octet-stream",
            })
            manifest["entries"].sort(key=lambda item: item["path"])
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            with self.assertRaisesRegex(
                RuntimeArchiveVerificationError, "archive_schema_file_set_mismatch"
            ):
                self.verify_with_fixtures(archive, anchor_key, tsa_ca)


    def test_provenance_cannot_contain_unbound_additional_inputs(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            archive, anchor_key, tsa_ca = self.make_archive(Path(temp))
            stage_path = archive / "workflow/stages/alpha.json"
            stage = json.loads(stage_path.read_text(encoding="utf-8"))
            stage["artifact_provenance"]["inputs"].append(
                {"ref": "unbound:artifact", "artifact_type": "workflow.stage_input"}
            )
            self.rewrite_archive_json(
                archive, "workflow/stages/alpha.json", json.dumps(stage)
            )
            with self.assertRaisesRegex(
                RuntimeArchiveVerificationError,
                "stage_provenance_input_ref_mismatch:alpha",
            ):
                self.verify_with_fixtures(archive, anchor_key, tsa_ca)

    def test_provenance_input_ref_must_match_signed_stage_handoff(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            archive, anchor_key, tsa_ca = self.make_archive(Path(temp))
            stage_path = archive / "workflow/stages/alpha.json"
            stage = json.loads(stage_path.read_text(encoding="utf-8"))
            stage["artifact_provenance"]["inputs"][0]["ref"] = "unrelated:artifact"
            self.rewrite_archive_json(
                archive, "workflow/stages/alpha.json", json.dumps(stage)
            )
            with self.assertRaisesRegex(
                RuntimeArchiveVerificationError,
                "stage_provenance_input_ref_mismatch:alpha",
            ):
                self.verify_with_fixtures(archive, anchor_key, tsa_ca)

    def test_external_trust_anchor_is_mandatory(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            archive, _, tsa_ca = self.make_archive(Path(temp))
            with self.assertRaisesRegex(RuntimeArchiveVerificationError, "external_trust_anchors_required"):
                verify_runtime_archive_cryptographically(archive, {"timestamp_ca_file": tsa_ca})

    def test_signed_execution_context_mismatch_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            archive, anchor_key, tsa_ca = self.make_archive(Path(temp), bad_context=True)
            with (
                patch(
                    "runtime_archive_verification.verify_history_anchor",
                    return_value={
                        "status": "signed_checkpoint_verified",
                        "checkpoint": {"event_count": 0, "head_sha256": "0" * 64},
                        "timestamp": {"status": "verified"},
                    },
                ),
                patch(
                    "runtime_archive_verification.validate_provenance_envelope",
                    return_value={"status": "passed", "errors": []},
                ),
            ):
                with patch("runtime_archive_verification.verify_archived_bundle") as stage_verifier:
                    with self.assertRaisesRegex(
                        RuntimeArchiveVerificationError, "signed_execution_context_mismatch"
                    ):
                        verify_runtime_archive_cryptographically(
                            archive,
                            {
                                "history_anchor_public_key": anchor_key,
                                "history_anchor_key_id": "external-anchor",
                        "expected_history_log_id": "security-key-lifecycle",
                        "expected_archive_verification_policy_version": 1,
                                "timestamp_ca_file": tsa_ca,
                            },
                        )
                    stage_verifier.assert_not_called()

    def test_incomplete_run_cannot_be_reported_as_verified(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            archive, anchor_key, tsa_ca = self.make_archive(Path(temp))
            metadata_path = archive / "archive.json"
            metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
            metadata["run_status"] = "incomplete"
            metadata_path.write_text(json.dumps(metadata), encoding="utf-8")
            from runtime_run_archive import MANIFEST_NAME
            manifest_path = archive / MANIFEST_NAME
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            import hashlib
            data = metadata_path.read_bytes()
            entry = next(item for item in manifest["entries"] if item["path"] == "archive.json")
            entry["size"] = len(data)
            entry["sha256"] = hashlib.sha256(data).hexdigest()
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            with self.assertRaisesRegex(RuntimeArchiveVerificationError, "archive_run_not_completed"):
                verify_runtime_archive_cryptographically(archive, {
                    "history_anchor_public_key": anchor_key,
                    "history_anchor_key_id": "external-anchor",
                        "expected_history_log_id": "security-key-lifecycle",
                        "expected_archive_verification_policy_version": 1,
                    "timestamp_ca_file": tsa_ca,
                })


    def test_duplicate_keys_in_archived_history_fail_closed(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            archive, anchor_key, tsa_ca = self.make_archive(Path(temp))
            self.assert_duplicate_archive_json_rejected(
                archive, anchor_key, tsa_ca, "trust/history.json",
                '[{"event":{},"event":{}}]',
            )

    def test_duplicate_keys_in_archived_checkpoint_fail_closed(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            archive, anchor_key, tsa_ca = self.make_archive(Path(temp))
            self.assert_duplicate_archive_json_rejected(
                archive, anchor_key, tsa_ca, "trust/history-checkpoint.json",
                '{"event_count":0,"event_count":0,"head_sha256":"' + "0" * 64 + '"}',
            )

    def test_duplicate_keys_in_archived_history_anchor_fail_closed(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            archive, anchor_key, tsa_ca = self.make_archive(Path(temp))
            self.assert_duplicate_archive_json_rejected(
                archive, anchor_key, tsa_ca, "trust/history-anchor.json",
                '{"anchor_version":"1.0","anchor_version":"1.0","signature":"fixture"}',
            )

    def test_duplicate_keys_in_archived_stage_result_fail_closed(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            archive, anchor_key, tsa_ca = self.make_archive(Path(temp))
            self.assert_duplicate_archive_json_rejected(
                archive, anchor_key, tsa_ca, "workflow/stages/alpha.json",
                '{"stage":"alpha","stage":"alpha","status":"completed"}',
            )

    def test_duplicate_keys_in_archived_contract_fail_closed(self) -> None:
        import hashlib

        with tempfile.TemporaryDirectory() as temp:
            archive, anchor_key, tsa_ca = self.make_archive(Path(temp))
            contract_path = archive / "workflow/contract.json"
            contract_path.write_text(
                '{"workflow_id":"archive-test","workflow_id":"archive-test",'
                '"root_input_ref":"root","stages":[{"id":"alpha","skill_id":"alpha",'
                '"required_fields":["decision"]}]}',
                encoding="utf-8",
            )
            manifest_path = archive / "MANIFEST.json"
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            entry = next(item for item in manifest["entries"] if item["path"] == "workflow/contract.json")
            data = contract_path.read_bytes()
            entry["size"] = len(data)
            entry["sha256"] = hashlib.sha256(data).hexdigest()
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            with self.assertRaisesRegex(
                RuntimeArchiveVerificationError, "invalid_archive_json:workflow/contract.json"
            ):
                self.verify_with_fixtures(archive, anchor_key, tsa_ca)


    def test_external_trust_inputs_are_snapshotted_before_verification(self) -> None:
        import runtime_archive_verification as verification_module

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "trust").mkdir()
            (root / "trust" / "registry.json").write_bytes(b"original registry")
            sources = {
                "history_anchor_public_key": root / "anchor.pem",
                "timestamp_ca_file": root / "tsa-ca.pem",
                "timestamp_untrusted_chain_file": root / "tsa-chain.pem",
                "historical_tsa_crl_file": root / "historical.crl",
                "current_tsa_crl_file": root / "current.crl",
            }
            original = {}
            for field, path in sources.items():
                original[field] = f"original:{field}".encode("ascii")
                path.write_bytes(original[field])

            def verify_after_replacement(
                archive_root: Path, trust_policy: dict[str, object],
                now: object = None, registry_snapshot: Path | None = None,
                tsa_trust_snapshot: object = None,
            ) -> dict[str, str]:
                self.assertEqual(
                    (archive_root / "MANIFEST.json").read_bytes(),
                    b"original manifest",
                )
                for path in sources.values():
                    path.write_bytes(b"attacker replacement")
                self.assertIsNotNone(registry_snapshot)
                self.assertEqual(registry_snapshot.read_bytes(), b"original registry")
                self.assertIsNotNone(tsa_trust_snapshot)
                self.assertEqual(
                    getattr(tsa_trust_snapshot, "trusted_ca_file"),
                    trust_policy["timestamp_ca_file"],
                )
                (root / "trust" / "registry.json").write_bytes(b"replaced registry")
                for field, expected in original.items():
                    snapshot_path = trust_policy[field]
                    self.assertIsInstance(snapshot_path, Path)
                    self.assertEqual(snapshot_path.read_bytes(), expected)
                return {"status": "snapshots_pinned"}

            verify_calls = 0

            def fake_archive_verification(
                archive_root: Path, file_validator: object = None,
                manifest_validator: object = None,
            ) -> dict[str, object]:
                nonlocal verify_calls
                verify_calls += 1
                if verify_calls == 1:
                    assert callable(file_validator)
                    file_validator("trust/registry.json", b"original registry")
                    assert callable(manifest_validator)
                    manifest_validator(b"original manifest")
                    (archive_root / "MANIFEST.json").write_bytes(b"{}")
                return {"status": "verified"}

            with (
                patch.object(
                    verification_module,
                    "verify_runtime_archive",
                    side_effect=fake_archive_verification,
                ),
                patch.object(
                    verification_module,
                    "_verify_runtime_archive_cryptographically_with_snapshots",
                    side_effect=verify_after_replacement,
                ),
            ):
                report = verify_runtime_archive_cryptographically(
                    root,
                    {
                        **{field: path for field, path in sources.items()},
                        "history_anchor_key_id": "external-anchor",
                        "expected_history_log_id": "security-key-lifecycle",
                        "expected_archive_verification_policy_version": 1,
                    },
                )
            self.assertEqual(report["status"], "snapshots_pinned")


    def test_archive_semantic_verification_uses_manifest_verified_snapshot(self) -> None:
        import runtime_archive_verification as verification_module

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            archive, anchor_key, tsa_ca = self.make_archive(root)
            contract_relative = "workflow/contract.json"
            original_contract = (archive / contract_relative).read_bytes()

            def verify_snapshot(
                archive_root: Path, trust_policy: dict[str, object],
                now: object = None, registry_snapshot: Path | None = None,
                tsa_trust_snapshot: object = None,
            ) -> dict[str, str]:
                self.assertNotEqual(archive_root, archive)
                self.assertEqual(
                    (archive_root / contract_relative).read_bytes(),
                    original_contract,
                )
                (archive / contract_relative).write_bytes(b"attacker replacement")
                self.assertEqual(
                    (archive_root / contract_relative).read_bytes(),
                    original_contract,
                )
                self.assertIsNotNone(registry_snapshot)
                self.assertIsNotNone(tsa_trust_snapshot)
                return {"status": "verified_snapshot_used"}

            with patch.object(
                verification_module,
                "_verify_runtime_archive_cryptographically_with_snapshots",
                side_effect=verify_snapshot,
            ):
                report = verify_runtime_archive_cryptographically(
                    archive,
                    {
                        "history_anchor_public_key": anchor_key,
                        "history_anchor_key_id": "external-anchor",
                        "expected_history_log_id": "security-key-lifecycle",
                        "expected_archive_verification_policy_version": 1,
                        "timestamp_ca_file": tsa_ca,
                    },
                )
            self.assertEqual(report["status"], "verified_snapshot_used")


    def test_file_sha256_uses_bounded_no_follow_reads(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            regular = root / "trusted.pem"
            regular.write_bytes(b"trusted bytes")
            import hashlib

            self.assertEqual(
                _file_sha256(regular, "fixture"),
                hashlib.sha256(b"trusted bytes").hexdigest(),
            )
            oversized = root / "oversized.pem"
            oversized.write_bytes(b"x" * (16 * 1024 * 1024 + 1))
            with self.assertRaisesRegex(
                RuntimeArchiveVerificationError, "fixture_unreadable"
            ):
                _file_sha256(oversized, "fixture")
            link = root / "linked.pem"
            link.symlink_to(regular)
            with self.assertRaisesRegex(
                RuntimeArchiveVerificationError, "fixture_unreadable"
            ):
                _file_sha256(link, "fixture")


    def test_registry_snapshot_reader_is_bounded_and_rejects_symlinks(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            registry = root / "registry.json"
            registry.write_text('{"registry_version":"1.0","keys":[]}', encoding="utf-8")
            self.assertEqual(_read_registry_snapshot(registry)["registry_version"], "1.0")
            oversized = root / "oversized.json"
            oversized.write_bytes(b" " * (16 * 1024 * 1024 + 1))
            with self.assertRaisesRegex(
                RuntimeArchiveVerificationError, "invalid_archive_json"
            ):
                _read_registry_snapshot(oversized)
            link = root / "linked.json"
            link.symlink_to(registry)
            with self.assertRaisesRegex(
                RuntimeArchiveVerificationError, "invalid_archive_json"
            ):
                _read_registry_snapshot(link)


if __name__ == "__main__":
    unittest.main()
