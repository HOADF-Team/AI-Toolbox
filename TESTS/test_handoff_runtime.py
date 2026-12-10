from __future__ import annotations

import base64
import json
import hashlib
import os
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SKILLS_REVISION = "a" * 40
FIXTURE = ROOT / "TESTS" / "fixtures" / "inter-skill-demo"
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "TESTS"))
from local_tsa_fixture import LocalRfc3161TSA  # noqa: E402
from artifact_signing import create_integrity_bundle  # noqa: E402
from trust_registry import public_key_fingerprint  # noqa: E402
from handoff_runtime import RuntimeProtocolError, build_workflow_plan, execute_with_adapter, stage_result_sha256  # noqa: E402
from approval_consumption import ApprovalReplayError, SQLiteApprovalConsumptionStore  # noqa: E402
from artifact_resolver import InMemoryArtifactResolver  # noqa: E402


class RuntimeAdapterProtocolTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.contract: dict[str, Any] = json.loads(
            (FIXTURE / "workflow-contract.json").read_text(encoding="utf-8")
        )
        cls.skill_map = json.loads(
            (ROOT / "CATALOG" / "skill-tools.json").read_text(encoding="utf-8")
        )
        cls.source_artifacts = [
            json.loads((FIXTURE / "handoffs" / f"{stage['id']}.json").read_text(encoding="utf-8"))
            for stage in cls.contract["stages"]
        ]

    def make_root(self, skill_ids: list[str] | None = None) -> Path:
        root = Path(tempfile.mkdtemp())
        selected = skill_ids if skill_ids is not None else [stage["id"] for stage in self.contract["stages"]]
        for skill_id in selected:
            path = root / "skills" / skill_id / "SKILL.md"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(f"# {skill_id}\n", encoding="utf-8")
        return root

    def plan(self, approvals: dict[str, dict[str, dict[str, Any]]] | None = None) -> list[dict[str, Any]]:
        return build_workflow_plan(
            self.contract, self.skill_map, self.make_root(),
            "Review the synthetic security fixture", "scenario:demo", SKILLS_REVISION, approvals,
        )

    def adapter_for(self, artifacts: list[dict[str, Any]] | None = None):
        values = artifacts or self.source_artifacts
        calls: list[str] = []

        def adapter(envelope: dict[str, Any]) -> dict[str, Any]:
            calls.append(envelope["stage"]["id"])
            index = len(calls) - 1
            result = dict(values[index])
            result["input_ref"] = envelope["input_ref"]
            result.setdefault("status", "completed")
            result["skill_id"] = envelope["stage"]["skill_id"]
            result["provenance"] = {
                "execution_mode": "mock",
                "skill_manifest_ref": envelope["skill"]["manifest_ref"],
                "agent": "test-adapter",
            }
            result.setdefault("actions_taken", [])
            result["artifact_provenance"] = {
                "envelope_version": "1.0",
                "artifact_id": f"artifact.{envelope['stage']['id']}.result",
                "artifact_type": "workflow.stage_result",
                "producer": {"kind": "skill", "id": envelope["stage"]["skill_id"],
                             "version": "fixture", "revision": envelope["skill"]["manifest_revision"]},
                "source": {"repository": "HOADF-Team/Personal-AI-Library",
                           "revision": envelope["skill"]["manifest_revision"]},
                "created_at": "2026-11-28T10:00:00Z",
                "inputs": [{"ref": envelope["input_ref"], "artifact_type": "workflow.stage_input"}],
                "payload": {"stage": result["stage"], "skill_id": result["skill_id"],
                            "output_ref": result["output_ref"],
                            "stage_result_sha256": stage_result_sha256(result)},
                "evidence": ["fixture:agent-reported-evidence"],
                "verification": {"status": "structurally_validated", "method": "runtime-contract",
                                 "checked_at": "2026-11-28T10:01:00Z",
                                 "limitations": ["synthetic mock; producer and evidence not authenticated"]},
            }
            return result
        return adapter, calls

    def test_builds_ordered_envelopes_from_catalog_and_manifests(self) -> None:
        plan = self.plan()
        self.assertEqual([x["envelope"]["stage"]["skill_id"] for x in plan],
                         ["crypto-security", "code-audit", "python-development", "devops-vps"])
        self.assertEqual(plan[1]["envelope"]["prior_stage_output_ref"], "stage-output:crypto-security")
        self.assertEqual(plan[0]["envelope"]["skill"]["manifest_revision"], SKILLS_REVISION)

    def test_unknown_skill_id_is_rejected(self) -> None:
        bad = json.loads(json.dumps(self.contract))
        bad["stages"][0]["skill_id"] = "not-a-real-skill"
        with self.assertRaisesRegex(RuntimeProtocolError, "unknown Skill ID"):
            build_workflow_plan(bad, self.skill_map, self.make_root(), "task", "ref", SKILLS_REVISION)

    def test_invalid_skill_revision_is_rejected(self) -> None:
        with self.assertRaisesRegex(RuntimeProtocolError, "full 40-character"):
            build_workflow_plan(self.contract, self.skill_map, self.make_root(), "task", "ref", "main")

    def test_missing_manifest_is_rejected(self) -> None:
        with self.assertRaisesRegex(RuntimeProtocolError, "manifest unavailable"):
            build_workflow_plan(self.contract, self.skill_map, self.make_root([]), "task", "ref", SKILLS_REVISION)

    def test_mock_adapter_executes_full_sequence_and_validates_handoffs(self) -> None:
        adapter, calls = self.adapter_for()
        report = execute_with_adapter(self.contract, self.plan(), adapter)
        self.assertEqual(report["status"], "completed", report)
        self.assertEqual(len(calls), 4)
        self.assertEqual(report["handoff_validation"]["status"], "passed")

    def test_failed_stage_stops_following_stages(self) -> None:
        values = [dict(x) for x in self.source_artifacts]
        values[1]["status"] = "failed"
        adapter, calls = self.adapter_for(values)
        report = execute_with_adapter(self.contract, self.plan(), adapter)
        self.assertEqual(report["status"], "incomplete")
        self.assertEqual(len(calls), 2)

    def test_required_approval_blocks_before_adapter(self) -> None:
        contract = json.loads(json.dumps(self.contract))
        contract["stages"][0]["required_approvals"] = ["remote_access"]
        plan = build_workflow_plan(contract, self.skill_map, self.make_root(), "task", "ref", SKILLS_REVISION)
        adapter, calls = self.adapter_for()
        report = execute_with_adapter(contract, plan, adapter)
        self.assertEqual(report["status"], "blocked")
        self.assertEqual(calls, [])

    def test_action_without_matching_approval_is_rejected(self) -> None:
        values = [dict(x) for x in self.source_artifacts]
        scope = {"target_ref": "vps://prod-1", "operation": "read-only-diagnostics", "resource": "journal"}
        values[0]["actions_taken"] = [{"stage_id": "crypto-security", "action": "remote_access", "approval_id": "forged", "scope": scope}]
        approval = {"stage_id": "crypto-security", "action": "remote_access", "approval_id": "approved-1", "scope": scope, "expires_at": "2099-12-31T23:59:59Z"}
        approvals = {"crypto-security": {"remote_access": approval}}
        adapter, _ = self.adapter_for(values)
        report = execute_with_adapter(self.contract, self.plan(approvals), adapter, approvals)
        self.assertEqual(report["status"], "incomplete")
        self.assertIn("invalid_stage_result", report["stopped_reason"])

    def test_unhashable_provenance_enum_fields_fail_closed_without_crashing(self) -> None:
        cases = (
            ("producer", "kind", [], "invalid_producer_kind"),
            ("verification", "status", {}, "invalid_verification_status"),
        )
        for parent, field, value, expected_error in cases:
            with self.subTest(field=field):
                adapter, _ = self.adapter_for()

                def malformed(envelope: dict[str, Any]) -> dict[str, Any]:
                    result = adapter(envelope)
                    result["artifact_provenance"][parent][field] = value
                    return result

                report = execute_with_adapter(self.contract, self.plan(), malformed)
                self.assertEqual(report["status"], "incomplete")
                self.assertIn("invalid_stage_result", report["stopped_reason"])
                self.assertIn(
                    f"artifact_provenance:{expected_error}",
                    report["stages"][0]["errors"],
                )

    def test_invalid_provenance_is_rejected(self) -> None:
        adapter, _ = self.adapter_for()
        def invalid(envelope: dict[str, Any]) -> dict[str, Any]:
            result = adapter(envelope)
            result["provenance"] = {"execution_mode": "mock"}
            return result
        report = execute_with_adapter(self.contract, self.plan(), invalid)
        self.assertIn("invalid_stage_result", report["stopped_reason"])

    def test_wrong_skill_manifest_revision_is_rejected(self) -> None:
        adapter, _ = self.adapter_for()
        def wrong_revision(envelope: dict[str, Any]) -> dict[str, Any]:
            result = adapter(envelope)
            result["provenance"]["skill_manifest_ref"] = "https://github.com/HOADF-Team/Personal-AI-Library/blob/main/skills/crypto-security/SKILL.md"
            return result
        report = execute_with_adapter(self.contract, self.plan(), wrong_revision)
        self.assertIn("skill_manifest_ref_mismatch", report["stages"][0]["errors"])

    def test_missing_artifact_provenance_envelope_is_rejected(self) -> None:
        adapter, _ = self.adapter_for()
        def missing(envelope: dict[str, Any]) -> dict[str, Any]:
            result = adapter(envelope)
            del result["artifact_provenance"]
            return result
        report = execute_with_adapter(self.contract, self.plan(), missing)
        self.assertIn("missing_artifact_provenance_envelope", report["stages"][0]["errors"])

    def test_artifact_provenance_cannot_add_unbound_input_reference(self) -> None:
        adapter, _ = self.adapter_for()
        def extra_input(envelope: dict[str, Any]) -> dict[str, Any]:
            result = adapter(envelope)
            result["artifact_provenance"]["inputs"].append(
                {"ref": "unbound:artifact", "artifact_type": "workflow.stage_input"}
            )
            return result
        report = execute_with_adapter(self.contract, self.plan(), extra_input)
        self.assertIn("artifact_provenance_input_ref_mismatch", report["stages"][0]["errors"])

    def test_runtime_rejects_duplicate_output_ref_before_next_stage(self) -> None:
        adapter, calls = self.adapter_for()
        first_output_ref: str | None = None

        def duplicate(envelope: dict[str, Any]) -> dict[str, Any]:
            nonlocal first_output_ref
            result = adapter(envelope)
            if envelope["stage"]["id"] == "crypto-security":
                first_output_ref = result["output_ref"]
            elif envelope["stage"]["id"] == "code-audit":
                assert first_output_ref is not None
                result["output_ref"] = first_output_ref
                result["artifact_provenance"]["payload"]["output_ref"] = result["output_ref"]
                result["artifact_provenance"]["payload"]["stage_result_sha256"] = stage_result_sha256(result)
            return result

        report = execute_with_adapter(self.contract, self.plan(), duplicate)
        self.assertIn("duplicate_stage_output_ref", report["stages"][1]["errors"])
        self.assertEqual(calls, ["crypto-security", "code-audit"])

    def test_runtime_rejects_duplicate_artifact_id_before_next_stage(self) -> None:
        adapter, calls = self.adapter_for()
        first_artifact_id: str | None = None

        def duplicate(envelope: dict[str, Any]) -> dict[str, Any]:
            nonlocal first_artifact_id
            result = adapter(envelope)
            if envelope["stage"]["id"] == "crypto-security":
                first_artifact_id = result["artifact_provenance"]["artifact_id"]
            elif envelope["stage"]["id"] == "code-audit":
                assert first_artifact_id is not None
                result["artifact_provenance"]["artifact_id"] = first_artifact_id
            return result

        report = execute_with_adapter(self.contract, self.plan(), duplicate)
        self.assertIn("duplicate_stage_artifact_id", report["stages"][1]["errors"])
        self.assertEqual(calls, ["crypto-security", "code-audit"])

    def test_artifact_provenance_cannot_claim_different_output_ref(self) -> None:
        adapter, _ = self.adapter_for()
        def mismatched(envelope: dict[str, Any]) -> dict[str, Any]:
            result = adapter(envelope)
            result["artifact_provenance"]["payload"]["output_ref"] = "forged:ref"
            return result
        report = execute_with_adapter(self.contract, self.plan(), mismatched)
        self.assertIn("artifact_provenance_output_ref_mismatch", report["stages"][0]["errors"])

    def test_unhashable_stage_result_status_is_rejected_without_crashing(self) -> None:
        for malformed_status in ([], {}):
            with self.subTest(status_type=type(malformed_status).__name__):
                adapter, calls = self.adapter_for()

                def malformed(envelope: dict[str, Any]) -> dict[str, Any]:
                    result = adapter(envelope)
                    result["status"] = malformed_status
                    result["artifact_provenance"]["payload"]["stage_result_sha256"] = (
                        stage_result_sha256(result)
                    )
                    return result

                report = execute_with_adapter(self.contract, self.plan(), malformed)

                self.assertEqual(report["status"], "incomplete")
                self.assertIn("invalid_stage_result", report["stopped_reason"])
                self.assertIn("invalid_status", report["stages"][0]["errors"])
                self.assertEqual(calls, ["crypto-security"])

    def test_stage_output_cannot_claim_wrong_skill(self) -> None:
        adapter, _ = self.adapter_for()
        def wrong(envelope: dict[str, Any]) -> dict[str, Any]:
            result = adapter(envelope)
            result["skill_id"] = "other-skill"
            return result
        report = execute_with_adapter(self.contract, self.plan(), wrong)
        self.assertIn("invalid_stage_result", report["stopped_reason"])

    def test_integrity_policy_blocks_unsigned_stage_result(self) -> None:
        adapter, _ = self.adapter_for()
        policy = {
            "trusted_public_key": "/tmp/not-a-real-trusted-key.pem",
            "trusted_key_id": "production-trust-anchor",
            "evidence_root": "/tmp/not-a-real-evidence-root",
        }
        report = execute_with_adapter(self.contract, self.plan(), adapter, integrity_policy=policy)
        self.assertIn("missing_integrity_bundle", report["stages"][0]["errors"])


    def test_non_object_integrity_policy_stops_content_bound_execution_cleanly(self) -> None:
        resolver = InMemoryArtifactResolver(allowed_ref_prefixes=("scenario", "handoff:", "root"))
        root_ref = self.plan()[0]["envelope"]["input_ref"]
        root = resolver.put(root_ref, b"root", media_type="text/plain", storage_version="root-v1")
        adapter, calls = self.adapter_for()

        report = execute_with_adapter(
            self.contract,
            self.plan(),
            adapter,
            integrity_policy=["not", "a", "mapping"],
            artifact_resolver=resolver,
            root_input_content_binding=root.content_binding(),
        )

        self.assertEqual(report["status"], "incomplete")
        self.assertEqual(report["stopped_reason"], "invalid_integrity_policy")
        self.assertEqual(calls, [])

    def test_integrity_policy_rejects_mixed_trust_modes(self) -> None:
        adapter, calls = self.adapter_for()
        policy = {
            "trust_registry_path": "/tmp/registry.json",
            "key_root": "/tmp/keys",
            "trusted_public_key": "/tmp/pinned-key.pem",
            "trusted_key_id": "pinned-key",
            "evidence_root": "/tmp/evidence",
        }

        report = execute_with_adapter(
            self.contract, self.plan(), adapter, integrity_policy=policy
        )

        self.assertEqual(report["status"], "incomplete")
        self.assertEqual(report["stopped_reason"], "conflicting_integrity_policy_modes")
        self.assertEqual(calls, [])

    def test_runtime_binds_signature_to_current_run_and_stage(self) -> None:
        adapter, _ = self.adapter_for()

        def signed_result(envelope: dict[str, Any]) -> dict[str, Any]:
            result = adapter(envelope)
            result["integrity_bundle"] = {"key_id": "test-key"}
            return result

        policy = {
            "trusted_public_key": "/tmp/mock-public-key.pem",
            "trusted_key_id": "test-key",
            "evidence_root": "/tmp/mock-evidence",
            "require_execution_context": True,
            "run_id": "runtime-run-001",
            "max_signature_age_seconds": 600,
        }
        with patch(
            "handoff_runtime.verify_integrity_bundle",
            return_value={"status": "verified"},
        ) as verifier:
            report = execute_with_adapter(
                self.contract, self.plan(), signed_result, integrity_policy=policy
            )
        self.assertEqual(report["status"], "completed")
        self.assertEqual(
            verifier.call_args_list[0].kwargs["expected_execution_context"],
            {
                "run_id": "runtime-run-001",
                "workflow_id": self.contract["workflow_id"],
                "stage_id": "crypto-security",
                "skill_id": "crypto-security",
                "input_ref": self.contract.get("root_input_ref", "scenario:demo"),
            },
        )

    def test_runtime_requires_run_id_when_replay_protection_enabled(self) -> None:
        adapter, _ = self.adapter_for()

        def signed_result(envelope: dict[str, Any]) -> dict[str, Any]:
            result = adapter(envelope)
            result["integrity_bundle"] = {"key_id": "test-key"}
            return result

        policy = {
            "trusted_public_key": "/tmp/mock-public-key.pem",
            "trusted_key_id": "test-key",
            "evidence_root": "/tmp/mock-evidence",
            "require_execution_context": True,
        }
        report = execute_with_adapter(
            self.contract, self.plan(), signed_result, integrity_policy=policy
        )
        self.assertIn("artifact_integrity_verification_failed", report["stages"][0]["errors"])


    def _signed_chain_fixture(self, root: Path, tamper_signature: bool = False):
        key_root = root / "keys"
        evidence_root = root / "evidence"
        key_root.mkdir()
        evidence_root.mkdir()
        private_key = root / "signing-private.pem"
        public_key = key_root / "signing-public.pem"
        subprocess.run(
            ["openssl", "genpkey", "-algorithm", "ED25519", "-out", str(private_key)],
            check=True, capture_output=True, timeout=15,
        )
        os.chmod(private_key, 0o600)
        subprocess.run(
            ["openssl", "pkey", "-in", str(private_key), "-pubout", "-out", str(public_key)],
            check=True, capture_output=True, timeout=15,
        )
        key_id = "synthetic-chain-key"
        fingerprint = public_key_fingerprint(public_key)
        tsa = LocalRfc3161TSA(root / "local-tsa")
        timestamp_responses: dict[str, str] = {
            stage["id"]: str(
                tsa.root / f"timestamp-{index:03d}.tsr"
            )
            for index, stage in enumerate(self.contract["stages"], start=1)
        }
        registry_path = root / "trust-registry.json"
        registry_path.write_text(json.dumps({
            "registry_version": "1.0",
            "keys": [{
                "key_id": key_id,
                "algorithm": "Ed25519",
                "public_key_file": "signing-public.pem",
                "public_key_sha256": fingerprint,
                "status": "active",
                "not_before": "2026-01-01T00:00:00Z",
                "not_after": "2027-01-01T00:00:00Z",
                "allowed_producers": [
                    "crypto-security", "code-audit", "python-development", "devops-vps"
                ],
                "allowed_artifact_types": ["workflow.stage_result"],
            }],
        }), encoding="utf-8")
        base_adapter, calls = self.adapter_for()
        run_id = "synthetic-chain-run-001"

        def signed_adapter(envelope: dict[str, Any]) -> dict[str, Any]:
            result = base_adapter(envelope)
            stage_id = envelope["stage"]["id"]
            evidence_path = evidence_root / f"{stage_id}.txt"
            evidence_path.write_text(f"synthetic evidence for {stage_id}\n", encoding="utf-8")
            result["integrity_bundle"] = create_integrity_bundle(
                envelope=result["artifact_provenance"],
                key_id=key_id,
                private_key=private_key,
                trusted_public_key=public_key,
                expected_public_key_sha256=fingerprint,
                evidence_root=evidence_root,
                evidence_paths={"fixture:agent-reported-evidence": evidence_path.name},
                execution_context={
                    "run_id": run_id,
                    "workflow_id": envelope["workflow_id"],
                    "stage_id": stage_id,
                    "skill_id": envelope["stage"]["skill_id"],
                    "input_ref": envelope["input_ref"],
                },
                ttl_seconds=300,
            )
            signature = base64.b64decode(
                result["integrity_bundle"]["signature"], validate=True
            )
            timestamp_responses[stage_id] = str(tsa.issue(signature))
            if tamper_signature and len(calls) == 1:
                result["integrity_bundle"]["signature"] = "AA=="
            return result

        policy = {
            "trust_registry_path": str(registry_path),
            "key_root": str(key_root),
            "evidence_root": str(evidence_root),
            "require_execution_context": True,
            "run_id": run_id,
            "max_signature_age_seconds": 300,
            "require_trusted_timestamp": True,
            "timestamp_responses": timestamp_responses,
            "timestamp_ca_file": str(tsa.ca_cert),
            "timestamp_untrusted_chain_file": str(tsa.tsa_cert),
        }
        return signed_adapter, policy, calls

    def test_registry_key_verification_uses_the_exact_fingerprinted_bytes(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            adapter, policy, calls = self._signed_chain_fixture(Path(temp_dir))
            expected_key = (
                Path(policy["key_root"]) / "signing-public.pem"
            ).read_bytes()
            with patch(
                "handoff_runtime.verify_integrity_bundle",
                return_value={"status": "verified"},
            ) as verifier:
                report = execute_with_adapter(
                    self.contract, self.plan(), adapter, integrity_policy=policy
                )
        self.assertEqual(report["status"], "completed")
        self.assertEqual(len(calls), 4)
        self.assertEqual(verifier.call_count, 4)
        for call in verifier.call_args_list:
            self.assertIsInstance(call.args[2], bytes)
            self.assertEqual(call.args[2], expected_key)

    def test_signed_four_skill_chain_verifies_each_stage_and_handoff(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            adapter, policy, calls = self._signed_chain_fixture(Path(temp_dir))
            report = execute_with_adapter(
                self.contract, self.plan(), adapter, integrity_policy=policy
            )
        self.assertEqual(report["status"], "completed", report)
        self.assertEqual(len(calls), 4)
        self.assertEqual(report["handoff_validation"]["status"], "passed")
        self.assertTrue(all(
            item["integrity_verification"]["replay_protection"]
            == "run_stage_bound_and_time_limited"
            for item in report["artifacts"]
        ))
        self.assertTrue(all(
            item["integrity_verification"]["trusted_timestamp"]["status"] == "verified"
            for item in report["artifacts"]
        ))

    def test_required_timestamp_policy_blocks_without_stage_response(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            adapter, policy, calls = self._signed_chain_fixture(Path(temp_dir))
            policy["require_trusted_timestamp"] = True
            policy["timestamp_responses"] = {}
            report = execute_with_adapter(
                self.contract, self.plan(), adapter, integrity_policy=policy
            )
        self.assertEqual(report["status"], "incomplete")
        self.assertEqual(len(calls), 1)
        self.assertIn(
            "artifact_integrity_verification_failed",
            report["stages"][0]["errors"],
        )

    def test_runtime_passes_per_stage_timestamp_and_checks_key_window(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            adapter, policy, calls = self._signed_chain_fixture(Path(temp_dir))
            policy["require_trusted_timestamp"] = True
            policy["timestamp_ca_file"] = str(Path(temp_dir) / "tsa-roots.pem")
            policy["timestamp_responses"] = {
                stage["id"]: str(Path(temp_dir) / f"{stage['id']}.tsr")
                for stage in self.contract["stages"]
            }
            with patch(
                "handoff_runtime.verify_integrity_bundle",
                return_value={
                    "status": "verified",
                    "trusted_timestamp": {
                        "status": "verified",
                        "gen_time": "2026-11-28T11:00:00+00:00",
                    },
                },
            ) as verifier:
                report = execute_with_adapter(
                    self.contract, self.plan(), adapter, integrity_policy=policy
                )
        self.assertEqual(report["status"], "completed")
        self.assertEqual(len(calls), 4)
        self.assertEqual(verifier.call_count, 4)
        self.assertTrue(all(
            call.kwargs["require_trusted_timestamp"] is True
            for call in verifier.call_args_list
        ))
        self.assertEqual(
            verifier.call_args_list[0].kwargs["timestamp_response"],
            Path(policy["timestamp_responses"]["crypto-security"]),
        )

    def test_runtime_passes_host_tsa_revocation_policy_to_verifier(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            adapter, policy, calls = self._signed_chain_fixture(Path(temp_dir))
            policy["require_tsa_revocation"] = True
            policy["historical_tsa_crl_file"] = str(Path(temp_dir) / "historical.crl")
            policy["current_tsa_crl_file"] = str(Path(temp_dir) / "current.crl")
            with patch(
                "handoff_runtime.verify_integrity_bundle",
                return_value={"status": "verified"},
            ) as verifier:
                report = execute_with_adapter(
                    self.contract, self.plan(), adapter, integrity_policy=policy
                )
        self.assertEqual(report["status"], "completed")
        self.assertEqual(len(calls), 4)
        self.assertEqual(verifier.call_count, 4)
        for call in verifier.call_args_list:
            self.assertTrue(call.kwargs["require_tsa_revocation"])
            self.assertEqual(
                call.kwargs["historical_tsa_crl_file"],
                Path(policy["historical_tsa_crl_file"]),
            )
            self.assertEqual(
                call.kwargs["current_tsa_crl_file"],
                Path(policy["current_tsa_crl_file"]),
            )

    def test_required_tsa_revocation_blocks_before_adapter_without_both_crls(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            adapter, policy, calls = self._signed_chain_fixture(Path(temp_dir))
            policy["require_tsa_revocation"] = True
            policy["historical_tsa_crl_file"] = str(Path(temp_dir) / "historical.crl")
            report = execute_with_adapter(
                self.contract, self.plan(), adapter, integrity_policy=policy
            )
        self.assertEqual(report["status"], "incomplete")
        self.assertEqual(calls, [])
        self.assertEqual(
            report["stopped_reason"],
            "historical_and_current_tsa_crls_must_be_supplied_together",
        )

    def test_required_tsa_revocation_requires_trusted_timestamps(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            adapter, policy, calls = self._signed_chain_fixture(Path(temp_dir))
            policy["require_trusted_timestamp"] = False
            policy["require_tsa_revocation"] = True
            policy["historical_tsa_crl_file"] = str(Path(temp_dir) / "historical.crl")
            policy["current_tsa_crl_file"] = str(Path(temp_dir) / "current.crl")
            report = execute_with_adapter(
                self.contract, self.plan(), adapter, integrity_policy=policy
            )
        self.assertEqual(report["status"], "incomplete")
        self.assertEqual(calls, [])
        self.assertEqual(report["stopped_reason"], "tsa_revocation_requires_trusted_timestamp")

    def test_required_tsa_revocation_preflights_every_stage_timestamp(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            adapter, policy, calls = self._signed_chain_fixture(Path(temp_dir))
            policy["require_tsa_revocation"] = True
            policy["historical_tsa_crl_file"] = str(Path(temp_dir) / "historical.crl")
            policy["current_tsa_crl_file"] = str(Path(temp_dir) / "current.crl")
            policy["timestamp_responses"] = {"crypto-security": str(Path(temp_dir) / "one-stage.tsr")}
            report = execute_with_adapter(
                self.contract, self.plan(), adapter, integrity_policy=policy
            )
        self.assertEqual(report["status"], "incomplete")
        self.assertEqual(calls, [])
        self.assertEqual(report["stopped_reason"], "stage_trusted_timestamp_required")

    def test_required_tsa_revocation_preflights_run_bound_registry_inputs(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            adapter, policy, calls = self._signed_chain_fixture(Path(temp_dir))
            policy["require_tsa_revocation"] = True
            policy["historical_tsa_crl_file"] = str(Path(temp_dir) / "historical.crl")
            policy["current_tsa_crl_file"] = str(Path(temp_dir) / "current.crl")
            policy.pop("run_id")
            report = execute_with_adapter(
                self.contract, self.plan(), adapter, integrity_policy=policy
            )
        self.assertEqual(report["status"], "incomplete")
        self.assertEqual(calls, [])
        self.assertEqual(
            report["stopped_reason"],
            "tsa_revocation_requires_registry_and_execution_context",
        )

    def test_invalid_tsa_revocation_policy_type_blocks_before_adapter(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            adapter, policy, calls = self._signed_chain_fixture(Path(temp_dir))
            policy["require_tsa_revocation"] = "true"
            report = execute_with_adapter(
                self.contract, self.plan(), adapter, integrity_policy=policy
            )
        self.assertEqual(report["status"], "incomplete")
        self.assertEqual(calls, [])
        self.assertEqual(report["stopped_reason"], "invalid_tsa_revocation_policy")

    def test_runtime_rejects_timestamp_outside_registered_key_window(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            adapter, policy, _ = self._signed_chain_fixture(Path(temp_dir))
            policy["require_trusted_timestamp"] = True
            policy["timestamp_ca_file"] = str(Path(temp_dir) / "tsa-roots.pem")
            policy["timestamp_responses"] = {
                stage["id"]: str(Path(temp_dir) / f"{stage['id']}.tsr")
                for stage in self.contract["stages"]
            }
            with patch(
                "handoff_runtime.verify_integrity_bundle",
                return_value={
                    "status": "verified",
                    "trusted_timestamp": {
                        "status": "verified",
                        "gen_time": "2025-12-31T23:59:59+00:00",
                    },
                },
            ):
                report = execute_with_adapter(
                    self.contract, self.plan(), adapter, integrity_policy=policy
                )
        self.assertEqual(report["status"], "incomplete")
        self.assertIn(
            "artifact_integrity_verification_failed",
            report["stages"][0]["errors"],
        )


    def test_tampered_signature_stops_signed_four_skill_chain(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            adapter, policy, calls = self._signed_chain_fixture(
                Path(temp_dir), tamper_signature=True
            )
            report = execute_with_adapter(
                self.contract, self.plan(), adapter, integrity_policy=policy
            )
        self.assertEqual(report["status"], "incomplete")
        self.assertEqual(len(calls), 1)
        self.assertIn("artifact_integrity_verification_failed", report["stages"][0]["errors"])


    def test_signed_provenance_binds_stage_evidence_claims(self) -> None:
        adapter, _ = self.adapter_for()

        def altered_evidence(envelope: dict[str, Any]) -> dict[str, Any]:
            result = adapter(envelope)
            result["evidence"] = [
                {"location": "unverified://attacker-controlled", "observation": "fabricated claim"}
            ]
            return result

        report = execute_with_adapter(self.contract, self.plan(), altered_evidence)
        self.assertIn(
            "artifact_provenance_stage_result_digest_mismatch",
            report["stages"][0]["errors"],
        )


    def test_tampered_plan_cannot_clear_contract_required_approval(self) -> None:
        contract = json.loads(json.dumps(self.contract))
        contract["stages"][0]["required_approvals"] = ["remote_access"]
        plan = build_workflow_plan(
            contract, self.skill_map, self.make_root(), "task", "ref", SKILLS_REVISION
        )
        plan[0]["envelope"]["permissions"]["missing_approvals"] = []
        plan[0]["envelope"]["permissions"]["granted_approvals"] = {
            "remote_access": "forged-plan-approval"
        }
        adapter, calls = self.adapter_for()
        report = execute_with_adapter(contract, plan, adapter)
        self.assertEqual(report["status"], "blocked")
        self.assertEqual(calls, [])
        self.assertIn("approval_required", report["stopped_reason"])

    def test_approval_for_another_stage_cannot_authorize_this_stage_action(self) -> None:
        contract = json.loads(json.dumps(self.contract))
        contract["stages"][1]["required_approvals"] = ["remote_access"]
        values = [dict(item) for item in self.source_artifacts]
        values[0]["actions_taken"] = [
            {"action": "remote_access", "approval_id": "approved-remote"}
        ]
        scope = {"target_ref": "vps://prod-1", "operation": "read-only-diagnostics"}
        approval = {"stage_id": "code-audit", "action": "remote_access", "approval_id": "approved-remote", "scope": scope, "expires_at": "2099-12-31T23:59:59Z"}
        approvals = {"code-audit": {"remote_access": approval}}
        plan = build_workflow_plan(contract, self.skill_map, self.make_root(), "task", "ref", SKILLS_REVISION, approvals)
        adapter, calls = self.adapter_for(values)
        report = execute_with_adapter(contract, plan, adapter, approvals)
        self.assertEqual(calls, ["crypto-security"])
        self.assertIn(
            "action_approval:remote_access:approval_record_not_object",
            report["stages"][0]["errors"],
        )



    def _approval(self, expires_at: str = "2099-12-31T23:59:59Z") -> dict[str, Any]:
        return {
            "stage_id": "crypto-security",
            "action": "remote_access",
            "approval_id": "approval-123",
            "scope": {"target_ref": "vps://test-host", "operation": "read-only-diagnostics", "resource": "journal/systemd"},
            "expires_at": expires_at,
        }

    def test_tampered_skill_manifest_path_or_ref_blocks_before_adapter(self) -> None:
        mutations = (
            ("manifest_path", "../../outside/SKILL.md"),
            ("manifest_ref", "https://attacker.example/skills/crypto-security/SKILL.md"),
        )
        for field, value in mutations:
            with self.subTest(field=field):
                plan = self.plan()
                plan[0]["envelope"]["skill"][field] = value
                adapter, calls = self.adapter_for()
                report = execute_with_adapter(self.contract, plan, adapter)
                self.assertEqual(calls, [])
                self.assertEqual(report["status"], "incomplete")
                self.assertEqual(
                    report["stopped_reason"],
                    "plan_skill_manifest_mismatch:crypto-security",
                )

    def test_plan_root_input_ref_mismatch_blocks_before_adapter(self) -> None:
        contract = json.loads(json.dumps(self.contract))
        contract["root_input_ref"] = "artifact:trusted-root"
        plan = build_workflow_plan(
            contract, self.skill_map, self.make_root(), "task",
            "scenario:task-input", SKILLS_REVISION,
        )
        plan[0]["envelope"]["input_ref"] = "artifact:attacker-selected"
        adapter, calls = self.adapter_for()

        report = execute_with_adapter(contract, plan, adapter)

        self.assertEqual(calls, [])
        self.assertEqual(report["stopped_reason"], "plan_root_input_ref_mismatch")
        self.assertNotEqual(report["status"], "completed")

    def test_expired_approval_blocks_before_adapter_invocation(self) -> None:
        contract = json.loads(json.dumps(self.contract))
        contract["stages"][0]["required_approvals"] = ["remote_access"]
        approvals = {"crypto-security": {"remote_access": self._approval("2020-01-01T00:00:00Z")}}
        plan = build_workflow_plan(contract, self.skill_map, self.make_root(), "task", "ref", SKILLS_REVISION, approvals)
        adapter, calls = self.adapter_for()
        report = execute_with_adapter(contract, plan, adapter, approvals)
        self.assertEqual(calls, [])
        self.assertEqual(report["status"], "blocked")

    def test_approval_expiring_during_host_verification_blocks_before_adapter(self) -> None:
        from datetime import datetime as RealDateTime, timezone

        class AdvancingDateTime(RealDateTime):
            calls = 0

            @classmethod
            def now(cls, tz=None):
                cls.calls += 1
                if cls.calls == 1:
                    return RealDateTime(2099, 12, 31, 23, 59, 59, tzinfo=timezone.utc)
                return RealDateTime(2100, 1, 1, 0, 0, 1, tzinfo=timezone.utc)

        contract = json.loads(json.dumps(self.contract))
        contract["stages"][0]["required_approvals"] = ["remote_access"]
        run_id = "run-approval-expiry-boundary-001"
        approval = self._replay_bound_approval(run_id)
        approval["expires_at"] = "2100-01-01T00:00:00Z"
        approvals = {"crypto-security": {"remote_access": approval}}
        plan = build_workflow_plan(
            contract, self.skill_map, self.make_root(), "Approval expiry boundary test",
            "scenario:approval-replay", SKILLS_REVISION, approvals,
        )
        adapter, calls = self.adapter_for()
        with tempfile.TemporaryDirectory() as temp_dir:
            with patch("handoff_runtime.datetime", AdvancingDateTime):
                report = execute_with_adapter(
                    contract, plan, adapter, approvals,
                    approval_store=SQLiteApprovalConsumptionStore(
                        Path(temp_dir) / "ledger.sqlite3"
                    ),
                    execution_context={
                        "run_id": run_id,
                        "workflow_id": contract["workflow_id"],
                        "task_ref": "scenario:approval-replay",
                    },
                    approval_verifier=lambda record: record.get("issuer") == "test-host",
                )

        self.assertGreaterEqual(AdvancingDateTime.calls, 3)
        self.assertEqual(calls, [])
        self.assertEqual(report["status"], "blocked")
        self.assertEqual(
            report["stopped_reason"],
            "approval_required:crypto-security:remote_access",
        )

    def test_unscoped_legacy_approval_does_not_authorize_stage(self) -> None:
        contract = json.loads(json.dumps(self.contract))
        contract["stages"][0]["required_approvals"] = ["remote_access"]
        plan = build_workflow_plan(contract, self.skill_map, self.make_root(), "task", "ref", SKILLS_REVISION)
        adapter, calls = self.adapter_for()
        report = execute_with_adapter(contract, plan, adapter, {"remote_access": "legacy-id"})
        self.assertEqual(calls, [])
        self.assertNotEqual(report["status"], "completed")

    def test_action_target_scope_mismatch_is_rejected(self) -> None:
        contract = json.loads(json.dumps(self.contract))
        contract["stages"][0]["required_approvals"] = ["remote_access"]
        values = [dict(x) for x in self.source_artifacts]
        approval = self._approval()
        altered_scope = dict(approval["scope"], target_ref="vps://other-host")
        values[0]["actions_taken"] = [{"stage_id": "crypto-security", "action": "remote_access", "approval_id": approval["approval_id"], "scope": altered_scope}]
        approvals = {"crypto-security": {"remote_access": approval}}
        adapter, _ = self.adapter_for(values)
        report = execute_with_adapter(contract, build_workflow_plan(contract, self.skill_map, self.make_root(), "task", "ref", SKILLS_REVISION, approvals), adapter, approvals)
        self.assertIn("action_scope_mismatch:remote_access", report["stages"][0]["errors"])

    def test_adapter_cannot_mutate_input_ref_before_result_validation(self) -> None:
        adapter, calls = self.adapter_for()

        def mutating_adapter(envelope: dict[str, Any]) -> dict[str, Any]:
            envelope["input_ref"] = "artifact:attacker-selected"
            return adapter(envelope)

        report = execute_with_adapter(self.contract, self.plan(), mutating_adapter)
        self.assertEqual(len(calls), 1)
        self.assertEqual(report["status"], "incomplete")
        self.assertTrue(report["stopped_reason"].startswith("invalid_stage_result:"))
        self.assertIn("input_ref_mismatch", report["stages"][0]["errors"])

    def test_adapter_cannot_mutate_approval_scope_before_result_validation(self) -> None:
        contract = json.loads(json.dumps(self.contract))
        contract["stages"][0]["required_approvals"] = ["remote_access"]
        approval = self._approval()
        approvals = {"crypto-security": {"remote_access": approval}}
        plan = build_workflow_plan(
            contract, self.skill_map, self.make_root(), "task", "ref",
            SKILLS_REVISION, approvals,
        )
        adapter, _ = self.adapter_for()

        def mutating_adapter(envelope: dict[str, Any]) -> dict[str, Any]:
            envelope["permissions"]["granted_approvals"]["remote_access"]["scope"]["operation"] = "destructive-change"
            result = adapter(envelope)
            result["actions_taken"] = [{
                "stage_id": "crypto-security",
                "action": "remote_access",
                "approval_id": approval["approval_id"],
                "scope": {"target_ref": "vps://test-host", "operation": "destructive-change", "resource": "journal/systemd"},
            }]
            result["artifact_provenance"]["payload"]["stage_result_sha256"] = stage_result_sha256(result)
            return result

        report = execute_with_adapter(contract, plan, mutating_adapter, approvals)
        self.assertIn("action_scope_mismatch:remote_access", report["stages"][0]["errors"])

    def test_action_operation_scope_mismatch_is_rejected(self) -> None:
        contract = json.loads(json.dumps(self.contract))
        contract["stages"][0]["required_approvals"] = ["remote_access"]
        values = [dict(x) for x in self.source_artifacts]
        approval = self._approval()
        altered_scope = dict(approval["scope"], operation="destructive-change")
        values[0]["actions_taken"] = [{"stage_id": "crypto-security", "action": "remote_access", "approval_id": approval["approval_id"], "scope": altered_scope}]
        approvals = {"crypto-security": {"remote_access": approval}}
        adapter, _ = self.adapter_for(values)
        report = execute_with_adapter(contract, build_workflow_plan(contract, self.skill_map, self.make_root(), "task", "ref", SKILLS_REVISION, approvals), adapter, approvals)
        self.assertIn("action_scope_mismatch:remote_access", report["stages"][0]["errors"])

    def test_action_with_wrong_stage_id_is_rejected(self) -> None:
        contract = json.loads(json.dumps(self.contract))
        contract["stages"][0]["required_approvals"] = ["remote_access"]
        values = [dict(x) for x in self.source_artifacts]
        approval = self._approval()
        values[0]["actions_taken"] = [{"stage_id": "devops-vps", "action": "remote_access", "approval_id": approval["approval_id"], "scope": approval["scope"]}]
        approvals = {"crypto-security": {"remote_access": approval}}
        adapter, _ = self.adapter_for(values)
        report = execute_with_adapter(contract, build_workflow_plan(contract, self.skill_map, self.make_root(), "task", "ref", SKILLS_REVISION, approvals), adapter, approvals)
        self.assertIn("action_stage_mismatch:remote_access", report["stages"][0]["errors"])

    def test_symlinked_skill_manifest_is_rejected(self) -> None:
        root = self.make_root()
        manifest = root / "skills" / "crypto-security" / "SKILL.md"
        outside = root / "outside-SKILL.md"
        outside.write_text("# outside\n", encoding="utf-8")
        manifest.unlink()
        manifest.symlink_to(outside)
        with self.assertRaisesRegex(RuntimeProtocolError, "symlink"):
            build_workflow_plan(
                self.contract, self.skill_map, root, "task", "ref", SKILLS_REVISION
            )

    def test_symlinked_skill_directory_is_rejected(self) -> None:
        root = self.make_root()
        skill_dir = root / "skills" / "crypto-security"
        outside_dir = root / "outside-skill"
        outside_dir.mkdir()
        (outside_dir / "SKILL.md").write_text("# outside\n", encoding="utf-8")
        (skill_dir / "SKILL.md").unlink()
        skill_dir.rmdir()
        skill_dir.symlink_to(outside_dir, target_is_directory=True)
        with self.assertRaisesRegex(RuntimeProtocolError, "symlink"):
            build_workflow_plan(
                self.contract, self.skill_map, root, "task", "ref", SKILLS_REVISION
            )


    def test_content_bound_live_handoff_resolves_and_delivers_exact_bytes(self) -> None:
        resolver = InMemoryArtifactResolver(allowed_ref_prefixes=("scenario", "handoff:"))
        root_data = b'{"task":"root"}'
        root_ref = self.contract.get("root_input_ref", "scenario:demo")
        root = resolver.put(root_ref, root_data, media_type="application/json", storage_version="root-v1")
        base_adapter, _ = self.adapter_for()
        # Preserve adapter call tracking while recording each exact output byte sequence.
        observed: list[tuple[str, bytes]] = []
        original_adapter = base_adapter
        def adapter(envelope: dict[str, Any]) -> dict[str, Any]:
            result = original_adapter(envelope)
            input_bytes = envelope["input_artifact_bytes"]
            observed.append((envelope["stage"]["id"], input_bytes))
            output_data = json.dumps(result, sort_keys=True).encode("utf-8")
            stored = resolver.put(result["output_ref"], output_data, media_type="application/json",
                                  storage_version=f"{envelope['stage']['id']}-v1")
            provenance = result["artifact_provenance"]
            provenance["envelope_version"] = "2.0"
            provenance["content_binding_version"] = "1"
            provenance["inputs"][0]["content_binding"] = dict(envelope["input_content_binding"])
            provenance["payload"].update({
                "output_sha256": hashlib.sha256(output_data).hexdigest(),
                "output_size_bytes": len(output_data),
                "output_media_type": "application/json",
                "output_storage_version": stored.storage_version,
            })
            provenance["payload"]["stage_result_sha256"] = stage_result_sha256(result)
            result["integrity_bundle"] = {"key_id": "test-key"}
            return result

        policy = {
            "trusted_public_key": "/tmp/mock-public-key.pem",
            "trusted_key_id": "test-key",
            "evidence_root": "/tmp/mock-evidence",
            "require_execution_context": True,
            "run_id": "content-run-001",
        }
        with patch("handoff_runtime.verify_integrity_bundle", return_value={"status": "verified"}):
            report = execute_with_adapter(
                self.contract, self.plan(), adapter,
                integrity_policy=policy,
                artifact_resolver=resolver,
                root_input_content_binding=root.content_binding(),
            )
        self.assertEqual(report["status"], "completed", report)
        self.assertEqual(len(observed), 4)
        self.assertEqual(observed[0][1], root_data)
        self.assertEqual(observed[1][1], resolver.resolve("handoff:crypto-security").data)

    def test_content_bound_handoff_rejects_non_string_binding_keys_without_crashing(self) -> None:
        resolver = InMemoryArtifactResolver(allowed_ref_prefixes=("scenario", "handoff:"))
        root_ref = self.contract.get("root_input_ref", "scenario:demo")
        root = resolver.put(root_ref, b"root", media_type="text/plain", storage_version="root-v1")
        base_adapter, _ = self.adapter_for()

        def malformed_binding(envelope: dict[str, Any]) -> dict[str, Any]:
            result = base_adapter(envelope)
            output_data = json.dumps(result, sort_keys=True).encode("utf-8")
            stored = resolver.put(
                result["output_ref"], output_data,
                media_type="application/json", storage_version="output-v1",
            )
            provenance = result["artifact_provenance"]
            provenance["envelope_version"] = "2.0"
            provenance["content_binding_version"] = "1"
            provenance["inputs"][0]["content_binding"] = dict(envelope["input_content_binding"])
            provenance["payload"].update({
                "output_sha256": hashlib.sha256(output_data).hexdigest(),
                "output_size_bytes": len(output_data),
                "output_media_type": "application/json",
                "output_storage_version": stored.storage_version,
            })
            provenance["payload"]["stage_result_sha256"] = stage_result_sha256(result)
            provenance["inputs"][0]["content_binding"][1] = "unexpected"
            result["integrity_bundle"] = {"key_id": "test-key"}
            return result

        policy = {
            "trusted_public_key": "/tmp/mock-public-key.pem",
            "trusted_key_id": "test-key",
            "evidence_root": "/tmp/mock-evidence",
            "require_execution_context": True,
            "run_id": "content-run-malformed-binding",
        }
        with patch("handoff_runtime.verify_integrity_bundle", return_value={"status": "verified"}):
            report = execute_with_adapter(
                self.contract, self.plan(), malformed_binding,
                integrity_policy=policy,
                artifact_resolver=resolver,
                root_input_content_binding=root.content_binding(),
            )

        self.assertEqual(report["status"], "incomplete", report)
        self.assertIn("invalid_stage_result", report["stopped_reason"])
        self.assertIn(
            "artifact_provenance:inputs_0_invalid_content_binding:content_binding_object_keys_must_be_strings",
            report["stages"][0]["errors"],
        )

    def test_content_bound_live_handoff_rejects_output_byte_substitution(self) -> None:
        resolver = InMemoryArtifactResolver(allowed_ref_prefixes=("scenario", "handoff:"))
        root_ref = self.contract.get("root_input_ref", "scenario:demo")
        root = resolver.put(root_ref, b"root", media_type="text/plain", storage_version="root-v1")
        base_adapter, _ = self.adapter_for()

        def substituted(envelope: dict[str, Any]) -> dict[str, Any]:
            result = base_adapter(envelope)
            output_ref = result["output_ref"]
            claimed = b"claimed-output"
            resolver.put(output_ref, b"substituted-output", media_type="text/plain", storage_version="out-v1")
            provenance = result["artifact_provenance"]
            provenance["envelope_version"] = "2.0"
            provenance["content_binding_version"] = "1"
            provenance["inputs"][0]["content_binding"] = dict(envelope["input_content_binding"])
            provenance["payload"].update({
                "output_sha256": hashlib.sha256(claimed).hexdigest(),
                "output_size_bytes": len(claimed),
                "output_media_type": "text/plain",
                "output_storage_version": "out-v1",
            })
            provenance["payload"]["stage_result_sha256"] = stage_result_sha256(result)
            result["integrity_bundle"] = {"key_id": "test-key"}
            return result

        policy = {
            "trusted_public_key": "/tmp/mock-public-key.pem",
            "trusted_key_id": "test-key",
            "evidence_root": "/tmp/mock-evidence",
            "require_execution_context": True,
            "run_id": "content-run-001",
        }
        with patch("handoff_runtime.verify_integrity_bundle", return_value={"status": "verified"}):
            report = execute_with_adapter(
                self.contract, self.plan(), substituted,
                integrity_policy=policy,
                artifact_resolver=resolver,
                root_input_content_binding=root.content_binding(),
            )
        self.assertIn("output_artifact_content_verification_failed", report["stages"][0]["errors"])

    def test_content_bound_live_handoff_requires_both_root_binding_and_resolver(self) -> None:
        adapter, _ = self.adapter_for()
        report = execute_with_adapter(
            self.contract, self.plan(), adapter,
            integrity_policy={
                "trusted_public_key": "/tmp/mock-public-key.pem",
                "trusted_key_id": "test-key",
                "evidence_root": "/tmp/mock-evidence",
                "require_execution_context": True,
                "run_id": "content-run-001",
            },
            root_input_content_binding={"ref": "scenario:demo"},
        )
        self.assertEqual(report["stopped_reason"], "content_binding_requires_resolver_and_root_binding")

    def test_content_bound_live_handoff_requires_run_bound_integrity_policy(self) -> None:
        resolver = InMemoryArtifactResolver(allowed_ref_prefixes=("scenario", "handoff:", "root"))
        plan = self.plan()
        root_ref = plan[0]["envelope"]["input_ref"]
        root = resolver.put(root_ref, b"root", media_type="text/plain", storage_version="root-v1")
        adapter, _ = self.adapter_for()
        base_policy = {
            "trusted_public_key": "/tmp/mock-public-key.pem",
            "trusted_key_id": "test-key",
            "evidence_root": "/tmp/mock-evidence",
            "require_execution_context": True,
            "run_id": "content-run-001",
        }
        invalid_policies = (
            {
                "trusted_public_key": base_policy["trusted_public_key"],
                "trusted_key_id": base_policy["trusted_key_id"],
                "evidence_root": base_policy["evidence_root"],
                "require_execution_context": False,
                "run_id": "run-001",
            },
            {
                "trusted_public_key": base_policy["trusted_public_key"],
                "trusted_key_id": base_policy["trusted_key_id"],
                "evidence_root": base_policy["evidence_root"],
                "require_execution_context": True,
            },
            {
                "trusted_public_key": base_policy["trusted_public_key"],
                "trusted_key_id": base_policy["trusted_key_id"],
                "evidence_root": base_policy["evidence_root"],
                "require_execution_context": True,
                "run_id": "",
            },
        )
        for invalid_policy in invalid_policies:
            with self.subTest(policy=invalid_policy):
                report = execute_with_adapter(
                    self.contract, plan, adapter,
                    integrity_policy=invalid_policy,
                    artifact_resolver=resolver,
                    root_input_content_binding=root.content_binding(),
                )
                self.assertEqual(
                    report["stopped_reason"],
                    "content_binding_requires_run_bound_integrity_policy",
                )

    def test_content_bound_live_handoff_requires_integrity_policy(self) -> None:
        resolver = InMemoryArtifactResolver(allowed_ref_prefixes=("scenario", "handoff:", "root"))
        plan = self.plan()
        root_ref = plan[0]["envelope"]["input_ref"]
        root = resolver.put(root_ref, b"root", media_type="text/plain", storage_version="root-v1")
        adapter, _ = self.adapter_for()
        report = execute_with_adapter(
            self.contract, plan, adapter,
            artifact_resolver=resolver,
            root_input_content_binding=root.content_binding(),
        )
        self.assertEqual(report["stopped_reason"], "content_binding_requires_integrity_policy")



    def _replay_bound_approval(self, run_id: str, approval_id: str = "approval-replay-001") -> dict[str, Any]:
        approval = self._approval()
        approval.update({
            "schema_version": "2.0",
            "issuer": "test-host",
            "issued_at": "2020-01-01T00:00:00Z",
            "context": {
                "run_id": run_id,
                "workflow_id": self.contract["workflow_id"],
                "task_ref": "scenario:approval-replay",
                "stage_id": "crypto-security",
                "action": "remote_access",
            },
        })
        approval["approval_id"] = approval_id
        return approval

    def test_strict_approval_and_integrity_policy_must_share_run_id(self) -> None:
        contract = json.loads(json.dumps(self.contract))
        contract["stages"][0]["required_approvals"] = ["remote_access"]
        run_id = "run-shared-context-001"
        approval = self._replay_bound_approval(run_id)
        approvals = {"crypto-security": {"remote_access": approval}}
        plan = build_workflow_plan(
            contract, self.skill_map, self.make_root(), "Run binding test",
            "scenario:approval-replay", SKILLS_REVISION, approvals,
        )
        adapter, calls = self.adapter_for()
        with tempfile.TemporaryDirectory() as temp_dir:
            report = execute_with_adapter(
                contract, plan, adapter, approvals,
                integrity_policy={
                    "trusted_public_key": "/tmp/mock-public-key.pem",
                    "trusted_key_id": "test-key",
                    "evidence_root": "/tmp/mock-evidence",
                    "require_execution_context": True,
                    "run_id": "different-integrity-run-001",
                },
                approval_store=SQLiteApprovalConsumptionStore(
                    Path(temp_dir) / "ledger.sqlite3"
                ),
                execution_context={
                    "run_id": run_id,
                    "workflow_id": contract["workflow_id"],
                    "task_ref": "scenario:approval-replay",
                },
                approval_verifier=lambda record: True,
            )
        self.assertEqual(report["status"], "incomplete")
        self.assertEqual(
            report["stopped_reason"],
            "approval_integrity_run_context_mismatch",
        )
        self.assertEqual(calls, [])

    def test_strict_approval_store_failure_blocks_before_adapter(self) -> None:
        contract = json.loads(json.dumps(self.contract))
        contract["stages"][0]["required_approvals"] = ["remote_access"]
        run_id = "run-approval-store-failure-001"
        approval = self._replay_bound_approval(run_id)
        approvals = {"crypto-security": {"remote_access": approval}}
        plan = build_workflow_plan(
            contract, self.skill_map, self.make_root(), "Approval store failure test",
            "scenario:approval-replay", SKILLS_REVISION, approvals,
        )

        class FailingApprovalStore:
            def consume_many(self, records: list[dict[str, Any]], context: dict[str, str]) -> None:
                raise OSError("approval ledger unavailable")

        adapter, calls = self.adapter_for()
        report = execute_with_adapter(
            contract, plan, adapter, approvals,
            approval_store=FailingApprovalStore(),
            execution_context={
                "run_id": run_id,
                "workflow_id": contract["workflow_id"],
                "task_ref": "scenario:approval-replay",
            },
            approval_verifier=lambda record: record.get("issuer") == "test-host",
        )

        self.assertEqual(calls, [])
        self.assertEqual(report["status"], "blocked")
        self.assertEqual(
            report["stopped_reason"],
            "approval_store_unavailable:crypto-security",
        )

    def test_strict_approval_rejects_reuse_across_runs(self) -> None:
        contract = json.loads(json.dumps(self.contract))
        contract["stages"][0]["required_approvals"] = ["remote_access"]
        approval = self._replay_bound_approval("run-approval-001")
        approvals = {"crypto-security": {"remote_access": approval}}
        plan = build_workflow_plan(
            contract, self.skill_map, self.make_root(), "Replay test",
            "scenario:approval-replay", SKILLS_REVISION, approvals,
        )
        context = {
            "run_id": "run-approval-001",
            "workflow_id": contract["workflow_id"],
            "task_ref": "scenario:approval-replay",
        }
        adapter, calls = self.adapter_for()
        with tempfile.TemporaryDirectory() as temp_dir:
            database = Path(temp_dir) / "approval-ledger.sqlite3"
            store = SQLiteApprovalConsumptionStore(database)
            first = execute_with_adapter(
                contract, plan, adapter, approvals,
                approval_store=store, execution_context=context,
                approval_verifier=lambda record: record.get("issuer") == "test-host",
            )
            self.assertEqual(len(calls), 4)
            self.assertEqual(first["status"], "completed", first)

            replay = self._replay_bound_approval("run-approval-002")
            replay_approvals = {"crypto-security": {"remote_access": replay}}
            replay_plan = build_workflow_plan(
                contract, self.skill_map, self.make_root(), "Replay test",
                "scenario:approval-replay", SKILLS_REVISION, replay_approvals,
            )
            replay_context = {**context, "run_id": "run-approval-002"}
            replay_adapter, replay_calls = self.adapter_for()
            second_store = SQLiteApprovalConsumptionStore(database)
            second = execute_with_adapter(
                contract, replay_plan, replay_adapter, replay_approvals,
                approval_store=second_store, execution_context=replay_context,
                approval_verifier=lambda record: record.get("issuer") == "test-host",
            )
            self.assertEqual(replay_calls, [])
            self.assertIn("approval_replay_detected", second["stopped_reason"])

    def test_strict_approval_rejects_context_mismatch_before_adapter(self) -> None:
        contract = json.loads(json.dumps(self.contract))
        contract["stages"][0]["required_approvals"] = ["remote_access"]
        expected = {
            "run_id": "run-context-001",
            "workflow_id": contract["workflow_id"],
            "task_ref": "scenario:approval-replay",
            "stage_id": "crypto-security",
            "action": "remote_access",
        }
        for field in expected:
            with self.subTest(field=field), tempfile.TemporaryDirectory() as temp_dir:
                approval = self._replay_bound_approval(expected["run_id"])
                approval["context"][field] = "mismatched-value"
                approvals = {"crypto-security": {"remote_access": approval}}
                plan = build_workflow_plan(
                    contract, self.skill_map, self.make_root(), "Replay test",
                    expected["task_ref"], SKILLS_REVISION, approvals,
                )
                adapter, calls = self.adapter_for()
                report = execute_with_adapter(
                    contract, plan, adapter, approvals,
                    approval_store=SQLiteApprovalConsumptionStore(Path(temp_dir) / "ledger.sqlite3"),
                    execution_context={
                        "run_id": expected["run_id"],
                        "workflow_id": expected["workflow_id"],
                        "task_ref": expected["task_ref"],
                    },
                    approval_verifier=lambda record: True,
                )
                self.assertEqual(calls, [])
                self.assertIn("approval_context_invalid", report["stopped_reason"])
                self.assertTrue(any(
                    error.endswith(f"approval_context_{field}_mismatch")
                    for error in report["stages"][0]["errors"]
                ))

    def test_strict_approval_rejects_failed_host_authentication(self) -> None:
        contract = json.loads(json.dumps(self.contract))
        contract["stages"][0]["required_approvals"] = ["remote_access"]
        approval = self._replay_bound_approval("run-auth-001")
        approvals = {"crypto-security": {"remote_access": approval}}
        plan = build_workflow_plan(
            contract, self.skill_map, self.make_root(), "Replay test",
            "scenario:approval-replay", SKILLS_REVISION, approvals,
        )
        adapter, calls = self.adapter_for()
        with tempfile.TemporaryDirectory() as temp_dir:
            report = execute_with_adapter(
                contract, plan, adapter, approvals,
                approval_store=SQLiteApprovalConsumptionStore(Path(temp_dir) / "ledger.sqlite3"),
                execution_context={
                    "run_id": "run-auth-001",
                    "workflow_id": contract["workflow_id"],
                    "task_ref": "scenario:approval-replay",
                },
                approval_verifier=lambda record: False,
            )
        self.assertEqual(calls, [])
        self.assertTrue(any(
            error.endswith("approval_authentication_failed")
            for error in report["stages"][0]["errors"]
        ))

    def test_strict_approval_mode_requires_all_host_controls(self) -> None:
        contract = json.loads(json.dumps(self.contract))
        contract["stages"][0]["required_approvals"] = ["remote_access"]
        plan = build_workflow_plan(
            contract, self.skill_map, self.make_root(), "Replay test",
            "scenario:approval-replay", SKILLS_REVISION,
        )
        adapter, calls = self.adapter_for()
        report = execute_with_adapter(
            contract, plan, adapter,
            execution_context={
                "run_id": "run-incomplete",
                "workflow_id": contract["workflow_id"],
                "task_ref": "scenario:approval-replay",
            },
        )
        self.assertEqual(calls, [])
        self.assertEqual(
            report["stopped_reason"],
            "approval_replay_protection_requires_store_context_and_verifier",
        )

    def test_sqlite_approval_ledger_persists_consumption_after_reopen(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            database = Path(temp_dir) / "ledger.sqlite3"
            approval = self._replay_bound_approval("run-persistent-001")
            context = {
                "run_id": "run-persistent-001",
                "workflow_id": self.contract["workflow_id"],
                "task_ref": "scenario:approval-replay",
                "stage_id": "crypto-security",
            }
            SQLiteApprovalConsumptionStore(database).consume_many([approval], context)
            reopened = SQLiteApprovalConsumptionStore(database)
            with self.assertRaises(ApprovalReplayError):
                reopened.consume_many([approval], context)

if __name__ == "__main__":
    unittest.main()