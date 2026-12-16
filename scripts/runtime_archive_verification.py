"""Offline cryptographic audit of portable runtime-run archives.

Trust roots are supplied by the verifier host, never trusted merely because they
are bundled with the archive. This module is audit-only and cannot authorize handoff.
"""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any

from archival_verification import verify_archived_bundle
from handoff_contract import validate_handoff_chain
from handoff_runtime import stage_result_sha256
from artifact_provenance import validate_provenance_envelope
from runtime_run_archive import (
    MAX_ARCHIVE_FILES,
    verify_runtime_archive,
)
from safe_archive_io import SafeFileError, read_regular_file
from bounded_process import ProcessOutputLimitError, run_bounded_process
from trust_registry_history import (
    RFC3161TrustSnapshot,
    _make_rfc3161_trust_snapshot_from_pinned_paths,
    verify_history_anchor,
    verify_registry_history,
)
from strict_json import StrictJSONError, loads_strict
from artifact_content_binding import (
    ArtifactContentBindingError,
    validate_content_binding,
    validate_content_binding_pair,
)


class RuntimeArchiveVerificationError(ValueError):
    """Raised when an archive lacks authenticated, complete run evidence."""


_STAGE_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,63}$")

_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_GIT_REVISION = re.compile(r"^[0-9a-f]{40}$")
_TRUST_PIN_FIELDS = (
    "registry_sha256",
    "timestamp_ca_sha256",
    "history_anchor_public_key_spki_sha256",
)


def _file_sha256(path: Path, label: str) -> str:
    """Hash a bounded regular file through a pinned no-follow descriptor."""
    try:
        content = read_regular_file(
            path.parent, path.name, max_bytes=16 * 1024 * 1024,
            require_single_link=True,
        )
        return hashlib.sha256(content).hexdigest()
    except (OSError, SafeFileError) as exc:
        raise RuntimeArchiveVerificationError(f"{label}_unreadable") from exc


def _public_key_spki_sha256(path: Path) -> str:
    try:
        public_key_bytes = read_regular_file(
            path.parent, path.name, max_bytes=1024 * 1024,
            require_single_link=True,
        )
        completed = run_bounded_process(
            ["openssl", "pkey", "-pubin", "-inform", "PEM", "-outform", "DER"],
            input=public_key_bytes, check=False, timeout=15,
        )
    except (OSError, SafeFileError, subprocess.TimeoutExpired, ProcessOutputLimitError) as exc:
        raise RuntimeArchiveVerificationError("history_anchor_spki_export_failed") from exc
    if completed.returncode != 0 or not completed.stdout:
        raise RuntimeArchiveVerificationError("history_anchor_spki_export_failed")
    return hashlib.sha256(completed.stdout).hexdigest()


def _verify_trust_pin(policy: dict[str, Any], field: str, actual: str) -> None:
    expected = policy.get(field)
    if not isinstance(expected, str) or not _SHA256.fullmatch(expected):
        raise RuntimeArchiveVerificationError(f"strict_trust_pin_required:{field}")
    if not __import__("hmac").compare_digest(expected, actual):
        raise RuntimeArchiveVerificationError(f"trust_pin_mismatch:{field}")




def _safe_file(root: Path, relative: str) -> Path:
    if not isinstance(relative, str) or not relative or chr(92) in relative:
        raise RuntimeArchiveVerificationError("unsafe_archive_reference")
    rel = Path(relative)
    if rel.is_absolute() or any(part in {"", ".", ".."} for part in rel.parts):
        raise RuntimeArchiveVerificationError("unsafe_archive_reference")
    base = root.resolve(strict=True)
    current = base
    for part in rel.parts:
        current = current / part
        if current.is_symlink():
            raise RuntimeArchiveVerificationError("archive_symlink_not_allowed")
    try:
        resolved = current.resolve(strict=True)
        resolved.relative_to(base)
    except (OSError, ValueError) as exc:
        raise RuntimeArchiveVerificationError("archive_file_missing_or_outside_root") from exc
    if not resolved.is_file():
        raise RuntimeArchiveVerificationError("archive_reference_not_regular_file")
    return resolved


def _safe_directory(root: Path, relative: str) -> Path:
    if not isinstance(relative, str) or not relative or chr(92) in relative:
        raise RuntimeArchiveVerificationError("unsafe_archive_reference")
    rel = Path(relative)
    if rel.is_absolute() or any(part in {"", ".", ".."} for part in rel.parts):
        raise RuntimeArchiveVerificationError("unsafe_archive_reference")
    base = root.resolve(strict=True)
    current = base
    for part in rel.parts:
        current = current / part
        if current.is_symlink():
            raise RuntimeArchiveVerificationError("archive_symlink_not_allowed")
    try:
        resolved = current.resolve(strict=True)
        resolved.relative_to(base)
    except (OSError, ValueError) as exc:
        raise RuntimeArchiveVerificationError("archive_directory_missing_or_outside_root") from exc
    if not resolved.is_dir():
        raise RuntimeArchiveVerificationError("archive_reference_not_directory")
    return resolved


def _read_json(root: Path, relative: str) -> Any:
    try:
        return loads_strict(read_regular_file(root, relative, require_single_link=True).decode("utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, StrictJSONError) as exc:
        raise RuntimeArchiveVerificationError(f"invalid_archive_json:{relative}") from exc


def _read_registry_snapshot(path: Path) -> Any:
    """Load the archived registry from a bounded, pinned regular-file read."""
    try:
        raw = read_regular_file(
            path.parent, path.name, max_bytes=16 * 1024 * 1024,
            require_single_link=True,
        )
        return loads_strict(raw.decode("utf-8"))
    except (
        OSError, UnicodeDecodeError, json.JSONDecodeError, StrictJSONError
    ) as exc:
        raise RuntimeArchiveVerificationError(
            "invalid_archive_json:trust/registry.json"
        ) from exc



def _content_artifact_path(binding: dict[str, Any]) -> str:
    return f"workflow/artifacts/{binding['sha256']}"


def _verify_archived_content_binding(
    verified_files: dict[str, dict[str, Any]], binding: Any, stage_id: Any
) -> str:
    """Match a binding against bytes already read and hashed by archive verification."""
    try:
        normalized = validate_content_binding(binding)
    except ArtifactContentBindingError as exc:
        raise RuntimeArchiveVerificationError(
            f"stage_content_binding_invalid:{stage_id}:{exc}"
        ) from exc
    path = _content_artifact_path(normalized)
    entry = verified_files.get(path)
    if entry is None:
        raise RuntimeArchiveVerificationError(
            f"stage_content_artifact_unreadable:{stage_id}"
        )
    if entry.get("size") != normalized["size_bytes"]:
        raise RuntimeArchiveVerificationError(f"stage_content_size_mismatch:{stage_id}")
    if entry.get("sha256") != normalized["sha256"]:
        raise RuntimeArchiveVerificationError(f"stage_content_digest_mismatch:{stage_id}")
    return path


def _snapshot_external_trust_policy(
    trust_policy: dict[str, Any], directory: Path
) -> dict[str, Any]:
    """Copy host trust inputs once so pins and cryptographic checks share bytes."""
    snapshot = dict(trust_policy)
    fields = (
        ("history_anchor_public_key", "history-anchor-public-key.pem"),
        ("timestamp_ca_file", "timestamp-ca-bundle.pem"),
        ("timestamp_untrusted_chain_file", "timestamp-untrusted-chain.pem"),
        ("historical_tsa_crl_file", "historical-tsa.crl"),
        ("current_tsa_crl_file", "current-tsa.crl"),
    )
    for field, filename in fields:
        value = trust_policy.get(field)
        if value is None and field not in {"history_anchor_public_key", "timestamp_ca_file"}:
            continue
        if not isinstance(value, (str, Path)) or not str(value):
            raise RuntimeArchiveVerificationError("external_trust_anchor_policy_invalid")
        source = Path(value)
        try:
            content = read_regular_file(
                source.parent, source.name, max_bytes=16 * 1024 * 1024
            )
        except (OSError, SafeFileError) as exc:
            raise RuntimeArchiveVerificationError(
                f"external_trust_input_unavailable:{field}"
            ) from exc
        destination = directory / filename
        destination.write_bytes(content)
        snapshot[field] = destination
    return snapshot


def verify_runtime_archive_cryptographically(
    archive_root: Path,
    trust_policy: dict[str, Any],
    now: datetime | None = None,
) -> dict[str, Any]:
    """Verify using one immutable-in-process snapshot of each host trust input."""
    if not isinstance(trust_policy, dict):
        raise RuntimeArchiveVerificationError("external_trust_policy_required")
    required_policy = {
        "history_anchor_public_key", "history_anchor_key_id", "expected_history_log_id",
        "timestamp_ca_file", "expected_archive_verification_policy_version",
    }
    if not required_policy.issubset(trust_policy):
        raise RuntimeArchiveVerificationError("external_trust_anchors_required")
    expected_policy_version = trust_policy["expected_archive_verification_policy_version"]
    if type(expected_policy_version) is not int or expected_policy_version not in {1, 2}:
        raise RuntimeArchiveVerificationError("expected_archive_verification_policy_version_invalid")
    with tempfile.TemporaryDirectory(prefix="runtime-archive-trust-") as temp_dir:
        snapshot_directory = Path(temp_dir)
        snapshot_policy = _snapshot_external_trust_policy(
            trust_policy, snapshot_directory
        )

        # Capture the exact file bytes accepted by the package manifest. All
        # semantic and cryptographic checks below operate on this private copy,
        # never by reopening the mutable producer-supplied archive.
        archive_snapshot = snapshot_directory / "verified-archive"
        archive_snapshot.mkdir()

        def capture_verified_file(relative: str, data: bytes) -> None:
            output = archive_snapshot.joinpath(*Path(relative).parts)
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_bytes(data)

        manifest_snapshot: bytes | None = None

        def capture_verified_manifest(data: bytes) -> None:
            nonlocal manifest_snapshot
            manifest_snapshot = data

        try:
            verify_runtime_archive(
                Path(archive_root),
                file_validator=capture_verified_file,
                manifest_validator=capture_verified_manifest,
            )
            if manifest_snapshot is None:
                raise RuntimeArchiveVerificationError(
                    "verified_archive_manifest_snapshot_missing"
                )
            (archive_snapshot / "MANIFEST.json").write_bytes(manifest_snapshot)
            # Re-validate the captured package so the manifest and files in the
            # private snapshot are checked as one immutable set of bytes.
            verify_runtime_archive(archive_snapshot)
            registry_bytes = read_regular_file(
                archive_snapshot, "trust/registry.json",
                max_bytes=16 * 1024 * 1024, require_single_link=True,
            )
        except (OSError, SafeFileError) as exc:
            raise RuntimeArchiveVerificationError(
                "verified_archive_snapshot_failed"
            ) from exc
        registry_snapshot = snapshot_directory / "archived-trust-registry.json"
        registry_snapshot.write_bytes(registry_bytes)
        tsa_trust_snapshot = _make_rfc3161_trust_snapshot_from_pinned_paths(
            trusted_ca_file=snapshot_policy["timestamp_ca_file"],
            untrusted_chain_file=snapshot_policy.get("timestamp_untrusted_chain_file"),
            historical_tsa_crl_file=snapshot_policy.get("historical_tsa_crl_file"),
            current_tsa_crl_file=snapshot_policy.get("current_tsa_crl_file"),
        )
        return _verify_runtime_archive_cryptographically_with_snapshots(
            archive_snapshot, snapshot_policy, now, registry_snapshot, tsa_trust_snapshot
        )


def _verify_runtime_archive_cryptographically_with_snapshots(
    archive_root: Path,
    trust_policy: dict[str, Any],
    now: datetime | None = None,
    registry_snapshot: Path | None = None,
    tsa_trust_snapshot: RFC3161TrustSnapshot | None = None,
) -> dict[str, Any]:
    """Verify every stage signature, timestamp, registry history and handoff link.

    Required archive layout:
      workflow/contract.json
      workflow/stages/<stage-id>.json
      workflow/stages/<stage-id>/evidence/...
      trust/registry.json, trust/keys/..., trust/history.json,
      trust/history-checkpoint.json, trust/history-anchor.json,
      trust/registry-snapshots/<snapshot-sha256>.json
      trust/history-anchor.tsr and workflow/stages/<stage-id>/timestamp.tsr

    The history-anchor public key and TSA CA bundle are host-supplied trust roots.
    """
    if not isinstance(trust_policy, dict):
        raise RuntimeArchiveVerificationError("external_trust_policy_required")
    required_policy = {
        "history_anchor_public_key", "history_anchor_key_id", "expected_history_log_id",
        "timestamp_ca_file", "expected_archive_verification_policy_version",
    }
    if not required_policy.issubset(trust_policy):
        raise RuntimeArchiveVerificationError("external_trust_anchors_required")
    expected_policy_version = trust_policy["expected_archive_verification_policy_version"]
    if type(expected_policy_version) is not int or expected_policy_version not in {1, 2}:
        raise RuntimeArchiveVerificationError("expected_archive_verification_policy_version_invalid")
    anchor_key_value = trust_policy["history_anchor_public_key"]
    tsa_ca_value = trust_policy["timestamp_ca_file"]
    anchor_key_id = trust_policy["history_anchor_key_id"]
    expected_history_log_id = trust_policy["expected_history_log_id"]
    if (
        not isinstance(anchor_key_value, (str, Path))
        or not str(anchor_key_value)
        or not isinstance(tsa_ca_value, (str, Path))
        or not str(tsa_ca_value)
        or not isinstance(anchor_key_id, str)
        or not anchor_key_id.strip()
        or not isinstance(expected_history_log_id, str)
        or not expected_history_log_id.strip()
    ):
        raise RuntimeArchiveVerificationError("external_trust_anchor_policy_invalid")
    anchor_key = Path(anchor_key_value)
    tsa_ca = Path(tsa_ca_value)
    tsa_chain_value = trust_policy.get("timestamp_untrusted_chain_file")
    tsa_chain = Path(tsa_chain_value) if tsa_chain_value else None
    historical_crl_value = trust_policy.get("historical_tsa_crl_file")
    current_crl_value = trust_policy.get("current_tsa_crl_file")
    historical_crl = Path(historical_crl_value) if historical_crl_value else None
    current_crl = Path(current_crl_value) if current_crl_value else None
    require_timestamps = trust_policy.get("require_trusted_timestamps", True)
    require_tsa_revocation = trust_policy.get("require_tsa_revocation", False)
    if not isinstance(require_timestamps, bool):
        raise RuntimeArchiveVerificationError("invalid_timestamp_policy")
    if not isinstance(require_tsa_revocation, bool):
        raise RuntimeArchiveVerificationError("invalid_tsa_revocation_policy")
    if (historical_crl is None) != (current_crl is None):
        raise RuntimeArchiveVerificationError("historical_and_current_tsa_crls_must_be_supplied_together")
    if require_tsa_revocation and not require_timestamps:
        raise RuntimeArchiveVerificationError("tsa_revocation_requires_trusted_timestamp")
    if anchor_key.is_symlink() or not anchor_key.is_file():
        raise RuntimeArchiveVerificationError("external_history_anchor_key_unavailable")
    if tsa_ca.is_symlink() or not tsa_ca.is_file():
        raise RuntimeArchiveVerificationError("external_tsa_trust_bundle_unavailable")
    if tsa_chain is not None and (tsa_chain.is_symlink() or not tsa_chain.is_file()):
        raise RuntimeArchiveVerificationError("external_tsa_chain_unavailable")
    if historical_crl is not None and (historical_crl.is_symlink() or not historical_crl.is_file()):
        raise RuntimeArchiveVerificationError("external_historical_tsa_crl_unavailable")
    if current_crl is not None and (current_crl.is_symlink() or not current_crl.is_file()):
        raise RuntimeArchiveVerificationError("external_current_tsa_crl_unavailable")

    root = Path(archive_root)
    package_report = verify_runtime_archive(root)
    verified_archive_files = {
        item["path"]: item
        for item in package_report["files"]
        if isinstance(item, dict) and isinstance(item.get("path"), str)
    }
    metadata = _read_json(root, "archive.json")
    expected_toolbox_revision = trust_policy.get("expected_ai_toolbox_revision")
    if expected_toolbox_revision is not None:
        if (
            not isinstance(expected_toolbox_revision, str)
            or not _GIT_REVISION.fullmatch(expected_toolbox_revision)
        ):
            raise RuntimeArchiveVerificationError(
                "expected_ai_toolbox_revision_policy_invalid"
            )
        if metadata.get("ai_toolbox_revision") != expected_toolbox_revision:
            raise RuntimeArchiveVerificationError("archive_ai_toolbox_revision_mismatch")
    expected_run_id = trust_policy.get("expected_run_id")
    if expected_run_id is not None:
        if not isinstance(expected_run_id, str) or not expected_run_id.strip():
            raise RuntimeArchiveVerificationError("expected_run_id_policy_invalid")
        if metadata.get("run_id") != expected_run_id:
            raise RuntimeArchiveVerificationError("archive_run_id_mismatch")
    contract = _read_json(root, "workflow/contract.json")
    stages = contract.get("stages") if isinstance(contract, dict) else None
    if not isinstance(stages, list) or not stages:
        raise RuntimeArchiveVerificationError("archive_workflow_contract_invalid")
    if len(stages) > MAX_ARCHIVE_FILES:
        raise RuntimeArchiveVerificationError("archive_stage_count_limit_exceeded")
    expected_ids = [item.get("id") for item in stages if isinstance(item, dict)]
    if len(expected_ids) != len(stages) or any(
        not isinstance(item, str) or not _STAGE_ID.fullmatch(item) for item in expected_ids
    ):
        raise RuntimeArchiveVerificationError("archive_stage_ids_invalid")
    if metadata.get("stage_ids") != expected_ids:
        raise RuntimeArchiveVerificationError("archive_stage_sequence_metadata_mismatch")
    expected_skills = [item.get("skill_id", item["id"]) for item in stages]
    if metadata.get("skill_ids") != expected_skills:
        raise RuntimeArchiveVerificationError("archive_skill_sequence_metadata_mismatch")
    if metadata.get("workflow_id") != contract.get("workflow_id"):
        raise RuntimeArchiveVerificationError("archive_workflow_id_mismatch")
    if metadata.get("run_status") != "completed":
        raise RuntimeArchiveVerificationError("archive_run_not_completed")
    archive_policy = metadata.get("verification_policy")
    if not isinstance(archive_policy, dict):
        raise RuntimeArchiveVerificationError("archive_verification_policy_invalid")
    policy_version = metadata.get("verification_policy_version")
    if policy_version is not None and (type(policy_version) is not int or policy_version != 2):
        raise RuntimeArchiveVerificationError("unsupported_archive_verification_policy_version")
    effective_policy_version = 1 if policy_version is None else policy_version
    if effective_policy_version != expected_policy_version:
        raise RuntimeArchiveVerificationError("archive_verification_policy_version_mismatch")
    if expected_policy_version == 2:
        if archive_policy.get("require_trusted_timestamp") is not True or archive_policy.get("require_tsa_revocation") is not True:
            raise RuntimeArchiveVerificationError("archive_version_2_policy_invalid")
        # Host policy may strengthen, but never weaken, archive requirements.
        require_timestamps = True
        require_tsa_revocation = True
    else:
        if archive_policy.get("require_trusted_timestamp") is True and not require_timestamps:
            raise RuntimeArchiveVerificationError("archive_timestamp_policy_downgrade")
        if archive_policy.get("require_tsa_revocation") is True and not require_tsa_revocation:
            raise RuntimeArchiveVerificationError("archive_tsa_revocation_policy_downgrade")
    if require_tsa_revocation and historical_crl is None:
        raise RuntimeArchiveVerificationError("tsa_revocation_crls_required")
    use_tsa_crls = historical_crl is not None

    strict_pins = expected_policy_version == 2
    if strict_pins:
        _verify_trust_pin(
            trust_policy, "timestamp_ca_sha256",
            _file_sha256(tsa_ca, "external_tsa_trust_bundle"),
        )
        _verify_trust_pin(
            trust_policy, "history_anchor_public_key_spki_sha256",
            _public_key_spki_sha256(anchor_key),
        )

    registry_path = (
        registry_snapshot
        if registry_snapshot is not None
        else _safe_file(root, "trust/registry.json")
    )
    if strict_pins:
        _verify_trust_pin(
            trust_policy, "registry_sha256",
            _file_sha256(registry_path, "archived_trust_registry"),
        )
    key_root = _safe_directory(root, "trust/keys")
    history = _read_json(root, "trust/history.json")
    checkpoint = _read_json(root, "trust/history-checkpoint.json")
    anchor = _read_json(root, "trust/history-anchor.json")
    if not isinstance(history, list) or not isinstance(checkpoint, dict):
        raise RuntimeArchiveVerificationError("registry_history_package_invalid")
    if len(history) > MAX_ARCHIVE_FILES:
        raise RuntimeArchiveVerificationError("registry_history_event_count_limit_exceeded")

    # The package manifest proves byte integrity, but it is not itself a
    # cryptographic trust anchor. Enforce the verifier's schema-derived file
    # allowlist so an attacker cannot append an unrelated file and simply
    # rewrite MANIFEST.json to make the expanded package self-consistent.
    registry = _read_registry_snapshot(registry_path)
    registry_keys = registry.get("keys") if isinstance(registry, dict) else None
    if not isinstance(registry_keys, list):
        raise RuntimeArchiveVerificationError("trust_registry_package_invalid")
    if len(registry_keys) > MAX_ARCHIVE_FILES:
        raise RuntimeArchiveVerificationError("trust_registry_key_count_limit_exceeded")
    expected_archive_paths = {
        "archive.json",
        "workflow/contract.json",
        "trust/registry.json",
        "trust/history.json",
        "trust/history-checkpoint.json",
        "trust/history-anchor.json",
    }
    if len(expected_archive_paths) > MAX_ARCHIVE_FILES:
        raise RuntimeArchiveVerificationError("archive_expected_file_count_limit_exceeded")

    def add_expected_archive_path(relative: str) -> None:
        expected_archive_paths.add(relative)
        if len(expected_archive_paths) > MAX_ARCHIVE_FILES:
            raise RuntimeArchiveVerificationError("archive_expected_file_count_limit_exceeded")

    if require_timestamps:
        add_expected_archive_path("trust/history-anchor.tsr")
    for entry in registry_keys:
        if not isinstance(entry, dict) or not isinstance(entry.get("public_key_file"), str):
            raise RuntimeArchiveVerificationError("trust_registry_key_reference_invalid")
        key_path = entry["public_key_file"]
        key_parts = Path(key_path)
        if (
            not key_path or chr(92) in key_path or key_parts.is_absolute()
            or not key_parts.parts or key_parts.as_posix() != key_path
            or ":" in key_parts.parts[0]
            or any(part in {"", ".", ".."} for part in key_parts.parts)
        ):
            raise RuntimeArchiveVerificationError("trust_registry_key_reference_invalid")
        add_expected_archive_path(f"trust/keys/{key_path}")

    anchor_timestamp = None
    if require_timestamps:
        anchor_timestamp = _safe_file(root, "trust/history-anchor.tsr")
    anchor_report = verify_history_anchor(
        history, anchor, anchor_key, anchor_key_id, expected_history_log_id,
        timestamp_response=anchor_timestamp,
        timestamp_ca_file=tsa_ca if require_timestamps else None,
        timestamp_untrusted_chain_file=tsa_chain if require_timestamps else None,
        historical_tsa_crl_file=historical_crl if use_tsa_crls else None,
        current_tsa_crl_file=current_crl if use_tsa_crls else None,
        require_tsa_revocation=require_tsa_revocation,
        now=now,
        trust_snapshot=tsa_trust_snapshot,
    )
    if anchor_report.get("status") != "signed_checkpoint_verified":
        raise RuntimeArchiveVerificationError("registry_history_anchor_not_verified")
    if anchor_report.get("checkpoint") != checkpoint:
        raise RuntimeArchiveVerificationError("authenticated_history_checkpoint_mismatch")
    if require_timestamps and anchor_report.get("timestamp", {}).get("status") != "verified":
        raise RuntimeArchiveVerificationError("registry_history_anchor_timestamp_not_verified")

    snapshots: dict[str, dict[str, Any]] = {}
    for event_record in history:
        event = event_record.get("event", {}) if isinstance(event_record, dict) else {}
        digest = event.get("registry_sha256") if isinstance(event, dict) else None
        if isinstance(digest, str) and digest not in snapshots:
            if not re.fullmatch(r"[0-9a-f]{64}", digest):
                raise RuntimeArchiveVerificationError("invalid_registry_snapshot_reference")
            snapshot_path = f"trust/registry-snapshots/{digest}.json"
            snapshot = _read_json(root, snapshot_path)
            snapshots[digest] = snapshot
            add_expected_archive_path(snapshot_path)

    verify_registry_history(history, checkpoint, snapshots)
    stage_results: list[dict[str, Any]] = []
    stage_reports: list[dict[str, Any]] = []
    seen_artifact_ids: set[str] = set()
    total_evidence_entries = 0
    previous_content_binding: dict[str, Any] | None = None
    content_bound_mode: bool | None = None
    for stage_spec, stage_id in zip(stages, expected_ids, strict=True):
        result = _read_json(root, f"workflow/stages/{stage_id}.json")
        if not isinstance(result, dict):
            raise RuntimeArchiveVerificationError(f"stage_result_not_object:{stage_id}")
        if result.get("status") != "completed":
            raise RuntimeArchiveVerificationError(f"stage_not_completed:{stage_id}")
        envelope = result.get("artifact_provenance")
        bundle = result.get("integrity_bundle")
        if not isinstance(envelope, dict) or not isinstance(bundle, dict):
            raise RuntimeArchiveVerificationError(f"stage_signature_material_missing:{stage_id}")
        provenance_inputs = envelope.get("inputs")
        if (
            not isinstance(provenance_inputs, list)
            or len(provenance_inputs) != 1
            or not isinstance(provenance_inputs[0], dict)
            or provenance_inputs[0].get("ref") != result.get("input_ref")
        ):
            raise RuntimeArchiveVerificationError(f"stage_provenance_input_ref_mismatch:{stage_id}")
        provenance_evidence = envelope.get("evidence")
        if isinstance(provenance_evidence, list) and len(provenance_evidence) > MAX_ARCHIVE_FILES:
            raise RuntimeArchiveVerificationError(f"stage_provenance_evidence_count_limit_exceeded:{stage_id}")
        verification_metadata = envelope.get("verification")
        limitations = (
            verification_metadata.get("limitations")
            if isinstance(verification_metadata, dict) else None
        )
        if isinstance(limitations, list) and len(limitations) > MAX_ARCHIVE_FILES:
            raise RuntimeArchiveVerificationError(f"stage_provenance_limitation_count_limit_exceeded:{stage_id}")
        provenance_report = validate_provenance_envelope(envelope)
        if provenance_report.get("status") != "passed":
            raise RuntimeArchiveVerificationError(f"stage_provenance_invalid:{stage_id}")
        artifact_id = envelope.get("artifact_id")
        if not isinstance(artifact_id, str) or not artifact_id:
            raise RuntimeArchiveVerificationError(f"stage_provenance_invalid:{stage_id}")
        if artifact_id in seen_artifact_ids:
            raise RuntimeArchiveVerificationError(f"duplicate_stage_artifact_id:{stage_id}")
        seen_artifact_ids.add(artifact_id)
        if result.get("stage") != stage_id or result.get("skill_id") != stage_spec.get("skill_id", stage_id):
            raise RuntimeArchiveVerificationError(f"stage_identity_mismatch:{stage_id}")
        provenance_inputs = envelope.get("inputs")
        if (
            not isinstance(provenance_inputs, list)
            or len(provenance_inputs) != 1
            or not isinstance(provenance_inputs[0], dict)
            or provenance_inputs[0].get("ref") != result.get("input_ref")
        ):
            raise RuntimeArchiveVerificationError(f"stage_provenance_input_ref_mismatch:{stage_id}")

        is_content_bound = envelope.get("envelope_version") == "2.0"
        if content_bound_mode is None:
            content_bound_mode = is_content_bound
        elif content_bound_mode != is_content_bound:
            raise RuntimeArchiveVerificationError("mixed_content_binding_archive_versions")
        if is_content_bound:
            if envelope.get("content_binding_version") != "1":
                raise RuntimeArchiveVerificationError(f"stage_content_binding_version_invalid:{stage_id}")
            input_record = provenance_inputs[0]
            input_binding = input_record.get("content_binding")
            if not isinstance(input_binding, dict):
                raise RuntimeArchiveVerificationError(f"stage_input_content_binding_missing:{stage_id}")
            try:
                input_binding = validate_content_binding(input_binding)
            except ArtifactContentBindingError as exc:
                raise RuntimeArchiveVerificationError(f"stage_input_content_binding_invalid:{stage_id}:{exc}") from exc
            if input_binding.get("ref") != result.get("input_ref"):
                raise RuntimeArchiveVerificationError(f"stage_input_content_binding_ref_mismatch:{stage_id}")
            if previous_content_binding is None:
                if input_binding.get("ref") != contract.get("root_input_ref"):
                    raise RuntimeArchiveVerificationError("root_input_content_binding_ref_mismatch")
            else:
                try:
                    validate_content_binding_pair(previous_content_binding, input_binding)
                except ArtifactContentBindingError as exc:
                    raise RuntimeArchiveVerificationError(f"stage_handoff_content_binding_mismatch:{stage_id}:{exc}") from exc
            input_archive_path = _verify_archived_content_binding(verified_archive_files, input_binding, stage_id)
            add_expected_archive_path(input_archive_path)
            payload_v2 = envelope.get("payload")
            if not isinstance(payload_v2, dict):
                raise RuntimeArchiveVerificationError(f"stage_output_content_binding_missing:{stage_id}")
            output_binding = {
                "ref": payload_v2.get("output_ref"),
                "sha256": payload_v2.get("output_sha256"),
                "size_bytes": payload_v2.get("output_size_bytes"),
                "media_type": payload_v2.get("output_media_type"),
            }
            if "output_storage_version" in payload_v2:
                output_binding["storage_version"] = payload_v2["output_storage_version"]
            try:
                output_binding = validate_content_binding(output_binding)
            except ArtifactContentBindingError as exc:
                raise RuntimeArchiveVerificationError(f"stage_output_content_binding_invalid:{stage_id}:{exc}") from exc
            if output_binding.get("ref") != result.get("output_ref"):
                raise RuntimeArchiveVerificationError(f"stage_output_content_binding_ref_mismatch:{stage_id}")
            output_archive_path = _verify_archived_content_binding(verified_archive_files, output_binding, stage_id)
            add_expected_archive_path(output_archive_path)
            previous_content_binding = output_binding

        context = bundle.get("statement", {}).get("execution_context")
        expected_context = {
            "run_id": metadata["run_id"],
            "workflow_id": metadata["workflow_id"],
            "stage_id": stage_id,
            "skill_id": result["skill_id"],
            "input_ref": result.get("input_ref"),
        }
        if not isinstance(context, dict) or any(context.get(k) != v for k, v in expected_context.items()):
            raise RuntimeArchiveVerificationError(f"signed_execution_context_mismatch:{stage_id}")
        payload = envelope.get("payload", {})
        if (
            envelope.get("producer", {}).get("id") != result["skill_id"]
            or envelope.get("producer", {}).get("revision") != metadata["personal_ai_library_revision"]
            or envelope.get("source", {}).get("revision") != metadata["personal_ai_library_revision"]
            or payload.get("stage") != stage_id
            or payload.get("skill_id") != result["skill_id"]
            or payload.get("output_ref") != result.get("output_ref")
            or payload.get("stage_result_sha256") != stage_result_sha256(result)
        ):
            raise RuntimeArchiveVerificationError(f"signed_stage_result_binding_mismatch:{stage_id}")
        stage_result_path = f"workflow/stages/{stage_id}.json"
        add_expected_archive_path(stage_result_path)
        if require_timestamps:
            stage_timestamp_path = f"workflow/stages/{stage_id}/timestamp.tsr"
            timestamp_response = _safe_file(root, stage_timestamp_path)
            add_expected_archive_path(stage_timestamp_path)
        else:
            timestamp_response = None
        evidence_entries = bundle.get("statement", {}).get("evidence")
        if not isinstance(evidence_entries, list) or not evidence_entries:
            raise RuntimeArchiveVerificationError(f"stage_evidence_manifest_invalid:{stage_id}")
        if len(evidence_entries) > MAX_ARCHIVE_FILES:
            raise RuntimeArchiveVerificationError(f"stage_evidence_count_limit_exceeded:{stage_id}")
        total_evidence_entries += len(evidence_entries)
        if total_evidence_entries > MAX_ARCHIVE_FILES:
            raise RuntimeArchiveVerificationError("archive_total_evidence_count_limit_exceeded")
        seen_evidence_paths: set[str] = set()
        for evidence_entry in evidence_entries:
            evidence_name = evidence_entry.get("path") if isinstance(evidence_entry, dict) else None
            if not isinstance(evidence_name, str) or not evidence_name or chr(92) in evidence_name:
                raise RuntimeArchiveVerificationError(f"stage_evidence_reference_invalid:{stage_id}")
            evidence_parts = Path(evidence_name).parts
            evidence_path = Path(evidence_name)
            if (
                evidence_path.is_absolute() or not evidence_path.parts
                or evidence_path.as_posix() != evidence_name
                or ":" in evidence_path.parts[0]
                or any(part in {"", ".", ".."} for part in evidence_parts)
            ):
                raise RuntimeArchiveVerificationError(f"stage_evidence_reference_invalid:{stage_id}")
            if evidence_name in seen_evidence_paths:
                raise RuntimeArchiveVerificationError(f"stage_evidence_reference_duplicate:{stage_id}")
            seen_evidence_paths.add(evidence_name)
            add_expected_archive_path(
                f"workflow/stages/{stage_id}/evidence/{Path(*evidence_parts).as_posix()}"
            )
        report = verify_archived_bundle(
            envelope, bundle, registry_path, key_root,
            _safe_directory(root, f"workflow/stages/{stage_id}/evidence"),
            history_records=history,
            history_checkpoint=checkpoint,
            require_history=True,
            registry_snapshots=snapshots,
            timestamp_response=timestamp_response,
            timestamp_ca_file=tsa_ca if require_timestamps else None,
            timestamp_untrusted_chain_file=tsa_chain if require_timestamps else None,
            require_trusted_timestamp=require_timestamps,
            now=now,
            historical_tsa_crl_file=historical_crl if use_tsa_crls else None,
            current_tsa_crl_file=current_crl if use_tsa_crls else None,
            require_tsa_revocation=require_tsa_revocation,
            _tsa_trust_snapshot=tsa_trust_snapshot,
        )
        if report.get("status") != "archived_verified":
            raise RuntimeArchiveVerificationError(f"stage_archival_verification_failed:{stage_id}")
        if require_timestamps and report.get("trusted_timestamp", {}).get("status") != "verified":
            raise RuntimeArchiveVerificationError(f"stage_timestamp_not_verified:{stage_id}")
        stage_results.append(result)
        stage_reports.append({"stage": stage_id, "verification": report})

    actual_archive_paths = {item["path"] for item in package_report["files"]}
    if actual_archive_paths != expected_archive_paths:
        missing = sorted(expected_archive_paths - actual_archive_paths)
        unexpected = sorted(actual_archive_paths - expected_archive_paths)
        raise RuntimeArchiveVerificationError(
            "archive_schema_file_set_mismatch:"
            + ("missing=" + ",".join(missing) if missing else "")
            + (";unexpected=" + ",".join(unexpected) if unexpected else "")
        )

    chain_report = validate_handoff_chain(contract, stage_results)
    if chain_report.get("status") != "passed":
        raise RuntimeArchiveVerificationError("archived_handoff_chain_invalid")
    return {
        "status": "runtime_archive_cryptographically_verified",
        "run_id": metadata["run_id"],
        "run_identity_verification": {
            "status": (
                "host_expected_run_id_matched"
                if expected_run_id is not None
                else "archive_signed_context_only"
            ),
            "archive_run_id": metadata["run_id"],
            "host_expected_run_id": expected_run_id,
            "global_replay_prevention": "not_provided",
        },
        "workflow_id": metadata["workflow_id"],
        "ai_toolbox_revision_verification": {
            "status": (
                "host_expected_revision_matched"
                if expected_toolbox_revision is not None
                else "archive_metadata_only"
            ),
            "archive_revision": metadata.get("ai_toolbox_revision"),
            "host_expected_revision": expected_toolbox_revision,
            "execution_provenance": "not_independently_attested",
        },
        "archive_integrity": package_report,
        "history_anchor": anchor_report,
        "stages": stage_reports,
        "handoff_validation": chain_report,
        "verification_scope": "offline_audit_only",
        "tsa_revocation_policy": (
            "historical_and_current_crl_verified"
            if use_tsa_crls else "not_required_by_host_policy"
        ),
        "limitations": [
            "The host-supplied history-anchor public key and TSA trust bundle are the trust roots.",
            "Embedded registry keys are accepted only after historical registry and anchor verification.",
            "Verification is retrospective audit evidence; it never authorizes live runtime handoff or external actions.",
            "Stage signatures bind recorded actions_taken claims, including approval IDs and scopes, but host approval records are not archived or independently authenticated; offline verification cannot prove that a referenced approval was valid, unexpired, or scope-matched.",
            (
                "archive.json ai_toolbox_revision matches the host-pinned expected revision, but this comparison does not independently attest which revision the runtime actually executed."
                if expected_toolbox_revision is not None
                else "archive.json records ai_toolbox_revision, but no host-pinned expected revision was supplied; the value remains unverified metadata and is not bound to the signed stage execution context."
            ),
        ],
    }
