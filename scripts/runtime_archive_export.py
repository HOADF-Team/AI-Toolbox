"""Prepare complete, verifier-compatible cryptographic runtime archives.

This exporter accepts only an explicit source-file allowlist. It validates that the
allowlist is complete for the declared run and refuses private-key material.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path, PurePosixPath
from typing import Any, Callable

from runtime_run_archive import (
    MAX_ARCHIVE_DIRECTORIES,
    MAX_ARCHIVE_FILES,
    MAX_ARCHIVE_TOTAL_BYTES,
    RuntimeArchiveError,
    create_runtime_archive,
)
from safe_archive_io import SafeFileError, read_regular_file
from strict_json import StrictJSONError, loads_strict
from artifact_content_binding import (
    ArtifactContentBindingError,
    validate_content_binding,
    validate_content_binding_pair,
)


class RuntimeArchiveExportError(ValueError):
    """Raised when an export mapping is incomplete or unsafe."""


_SHA256 = re.compile(r"[0-9a-f]{64}$")
_STAGE_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,63}$")
MAX_ARCHIVE_PREFLIGHT_READ_BYTES = MAX_ARCHIVE_TOTAL_BYTES * 2
_PRIVATE_KEY_MARKERS = (
    b"-----BEGIN " + b"PRIVATE KEY-----",
    b"-----BEGIN ENCRYPTED " + b"PRIVATE KEY-----",
    b"-----BEGIN RSA " + b"PRIVATE KEY-----",
    b"-----BEGIN EC " + b"PRIVATE KEY-----",
    b"-----BEGIN DSA " + b"PRIVATE KEY-----",
    b"-----BEGIN OPENSSH " + b"PRIVATE KEY-----",
)


def _relative(value: str) -> PurePosixPath:
    if not isinstance(value, str) or not value or chr(92) in value:
        raise RuntimeArchiveExportError("unsafe_export_path")
    path = PurePosixPath(value)
    if path.is_absolute() or any(part in {"", ".", ".."} for part in path.parts):
        raise RuntimeArchiveExportError("unsafe_export_path")
    if path.as_posix() != value or ":" in path.parts[0]:
        raise RuntimeArchiveExportError("non_normalized_export_path")
    return path


def _source_bytes(root: Path, relative: str) -> bytes:
    try:
        return read_regular_file(root, relative, require_single_link=True)
    except (OSError, SafeFileError) as exc:
        if isinstance(exc, SafeFileError) and str(exc) == "hard_link_not_allowed":
            raise RuntimeArchiveExportError("source_hard_link_not_allowed") from exc
        raise RuntimeArchiveExportError("source_file_unavailable_or_unsafe") from exc


def _json_file(
    root: Path,
    files: dict[str, str],
    archive_path: str,
    read_source: Callable[[Path, str], bytes] = _source_bytes,
) -> Any:
    source_name = files.get(archive_path)
    if not isinstance(source_name, str):
        raise RuntimeArchiveExportError(f"required_export_file_missing:{archive_path}")
    try:
        return loads_strict(read_source(root, source_name).decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError, StrictJSONError) as exc:
        raise RuntimeArchiveExportError(f"invalid_export_json:{archive_path}") from exc


def create_cryptographic_runtime_archive(
    source_root: Path,
    destination: Path,
    metadata: dict[str, Any],
    files: dict[str, str],
) -> dict[str, Any]:
    """Create a complete archive layout accepted by the cryptographic verifier.

    files maps archive-relative paths to source-relative paths. The exporter
    derives the required package layout from the contract, stage integrity
    statements, trust registry, and registry history. It never searches for files
    or includes anything not explicitly mapped by the caller.
    """
    if not isinstance(metadata, dict) or not isinstance(files, dict):
        raise RuntimeArchiveExportError("metadata_and_file_map_required")
    if len(files) + 1 > MAX_ARCHIVE_FILES:
        raise RuntimeArchiveExportError("export_file_count_limit_exceeded")
    run_id = metadata.get("run_id")
    if not isinstance(run_id, str) or not run_id.strip():
        raise RuntimeArchiveExportError("export_run_id_required")
    policy = metadata.get("verification_policy")
    if not isinstance(policy, dict) or policy.get("require_trusted_timestamp") is not True:
        raise RuntimeArchiveExportError("cryptographic_archive_requires_trusted_timestamps")
    policy_version = metadata.get("verification_policy_version")
    if policy_version is not None and (type(policy_version) is not int or policy_version != 2):
        raise RuntimeArchiveExportError("unsupported_verification_policy_version")
    if policy_version == 2 and policy.get("require_tsa_revocation") is not True:
        raise RuntimeArchiveExportError("version_2_policy_requires_tsa_revocation")
    stage_ids = metadata.get("stage_ids")
    skill_ids = metadata.get("skill_ids")
    if isinstance(stage_ids, list) and len(stage_ids) > MAX_ARCHIVE_FILES:
        raise RuntimeArchiveExportError("export_stage_count_limit_exceeded")
    if (
        not isinstance(stage_ids, list) or not stage_ids
        or any(not isinstance(item, str) or not _STAGE_ID.fullmatch(item) for item in stage_ids)
        or len(set(stage_ids)) != len(stage_ids)
        or not isinstance(skill_ids, list) or len(skill_ids) != len(stage_ids)
        or any(not isinstance(item, str) or not item for item in skill_ids)
    ):
        raise RuntimeArchiveExportError("invalid_export_stage_metadata")

    normalized: dict[str, str] = {}
    archive_directories: set[str] = set()
    for archive_name, source_name in files.items():
        archive_relative = _relative(archive_name)
        archive_path = archive_relative.as_posix()
        source_path = _relative(source_name).as_posix()
        if archive_path in normalized:
            raise RuntimeArchiveExportError("duplicate_export_path")
        normalized[archive_path] = source_path
        for depth in range(1, len(archive_relative.parts)):
            archive_directories.add("/".join(archive_relative.parts[:depth]))
        if len(archive_directories) > MAX_ARCHIVE_DIRECTORIES:
            raise RuntimeArchiveExportError("export_directory_count_limit_exceeded")
    if len(normalized) + 1 > MAX_ARCHIVE_FILES:
        raise RuntimeArchiveExportError("export_file_count_limit_exceeded")

    source_base = Path(source_root).resolve(strict=True)
    preflight_read_bytes = 0
    source_digests: dict[str, str] = {}

    def read_preflight_source(root: Path, relative: str) -> bytes:
        nonlocal preflight_read_bytes
        data = _source_bytes(root, relative)
        preflight_read_bytes += len(data)
        if preflight_read_bytes > MAX_ARCHIVE_PREFLIGHT_READ_BYTES:
            raise RuntimeArchiveExportError("export_preflight_read_budget_exceeded")
        digest = hashlib.sha256(data).hexdigest()
        previous_digest = source_digests.setdefault(relative, digest)
        if previous_digest != digest:
            raise RuntimeArchiveExportError("export_source_changed_during_preflight")
        return data

    contract = _json_file(
        source_base, normalized, "workflow/contract.json", read_preflight_source
    )
    if not isinstance(contract, dict) or contract.get("workflow_id") != metadata.get("workflow_id"):
        raise RuntimeArchiveExportError("export_workflow_contract_mismatch")
    stages = contract.get("stages")
    if isinstance(stages, list) and len(stages) > MAX_ARCHIVE_FILES:
        raise RuntimeArchiveExportError("export_contract_stage_count_limit_exceeded")
    if not isinstance(stages, list) or [item.get("id") for item in stages if isinstance(item, dict)] != stage_ids:
        raise RuntimeArchiveExportError("export_contract_stage_sequence_mismatch")
    contract_skills = [
        item.get("skill_id", item.get("id")) if isinstance(item, dict) else None
        for item in stages
    ]
    if contract_skills != skill_ids:
        raise RuntimeArchiveExportError("export_contract_skill_sequence_mismatch")

    required_paths = {
        "workflow/contract.json",
        "trust/registry.json",
        "trust/history.json",
        "trust/history-checkpoint.json",
        "trust/history-anchor.json",
        "trust/history-anchor.tsr",
    }
    registry = _json_file(source_base, normalized, "trust/registry.json", read_preflight_source)
    history = _json_file(source_base, normalized, "trust/history.json", read_preflight_source)
    if not isinstance(registry, dict) or registry.get("registry_version") != "1.0":
        raise RuntimeArchiveExportError("export_trust_registry_invalid")
    if not isinstance(registry.get("keys"), list) or not registry["keys"]:
        raise RuntimeArchiveExportError("export_trust_registry_keys_required")
    if not isinstance(history, list):
        raise RuntimeArchiveExportError("export_registry_history_invalid")

    for entry in registry["keys"]:
        if not isinstance(entry, dict) or not isinstance(entry.get("public_key_file"), str):
            raise RuntimeArchiveExportError("export_registry_public_key_reference_invalid")
        public_key = _relative(entry["public_key_file"]).as_posix()
        required_paths.add(f"trust/keys/{public_key}")

    for record in history:
        event = record.get("event") if isinstance(record, dict) else None
        digest = event.get("registry_sha256") if isinstance(event, dict) else None
        if not isinstance(digest, str) or not _SHA256.fullmatch(digest):
            raise RuntimeArchiveExportError("export_history_snapshot_reference_invalid")
        required_paths.add(f"trust/registry-snapshots/{digest}.json")

    previous_content_binding: dict[str, Any] | None = None
    content_bound_mode: bool | None = None
    content_bindings: list[dict[str, Any]] = []
    for index, stage_id in enumerate(stage_ids):
        result_path = f"workflow/stages/{stage_id}.json"
        required_paths.add(result_path)
        required_paths.add(f"workflow/stages/{stage_id}/timestamp.tsr")
        result = _json_file(source_base, normalized, result_path, read_preflight_source)
        if not isinstance(result, dict) or result.get("status") != "completed":
            raise RuntimeArchiveExportError(f"export_stage_not_completed:{stage_id}")
        if result.get("stage") != stage_id or result.get("skill_id") != skill_ids[index]:
            raise RuntimeArchiveExportError(f"export_stage_identity_mismatch:{stage_id}")
        envelope = result.get("artifact_provenance")
        if not isinstance(envelope, dict):
            raise RuntimeArchiveExportError(f"export_stage_provenance_missing:{stage_id}")
        is_content_bound = envelope.get("envelope_version") == "2.0"
        if content_bound_mode is None:
            content_bound_mode = is_content_bound
        elif content_bound_mode != is_content_bound:
            raise RuntimeArchiveExportError("export_mixed_content_binding_versions")
        if is_content_bound:
            if envelope.get("content_binding_version") != "1":
                raise RuntimeArchiveExportError(f"export_content_binding_version_invalid:{stage_id}")
            inputs = envelope.get("inputs")
            if not isinstance(inputs, list) or len(inputs) != 1 or not isinstance(inputs[0], dict):
                raise RuntimeArchiveExportError(f"export_content_bound_input_invalid:{stage_id}")
            try:
                input_binding = validate_content_binding(inputs[0].get("content_binding"))
            except ArtifactContentBindingError as exc:
                raise RuntimeArchiveExportError(f"export_content_bound_input_invalid:{stage_id}:{exc}") from exc
            if input_binding.get("ref") != result.get("input_ref"):
                raise RuntimeArchiveExportError(f"export_content_bound_input_ref_mismatch:{stage_id}")
            if previous_content_binding is None:
                if input_binding.get("ref") != contract.get("root_input_ref"):
                    raise RuntimeArchiveExportError("export_root_input_content_binding_ref_mismatch")
            else:
                try:
                    validate_content_binding_pair(previous_content_binding, input_binding)
                except ArtifactContentBindingError as exc:
                    raise RuntimeArchiveExportError(f"export_content_binding_handoff_mismatch:{stage_id}:{exc}") from exc
            required_paths.add(f"workflow/artifacts/{input_binding['sha256']}")
            content_bindings.append(input_binding)
            payload_v2 = envelope.get("payload")
            if not isinstance(payload_v2, dict):
                raise RuntimeArchiveExportError(f"export_content_bound_output_invalid:{stage_id}")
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
                raise RuntimeArchiveExportError(f"export_content_bound_output_invalid:{stage_id}:{exc}") from exc
            if output_binding.get("ref") != result.get("output_ref"):
                raise RuntimeArchiveExportError(f"export_content_bound_output_ref_mismatch:{stage_id}")
            required_paths.add(f"workflow/artifacts/{output_binding['sha256']}")
            content_bindings.append(output_binding)
            previous_content_binding = output_binding
        bundle = result.get("integrity_bundle")
        if not isinstance(bundle, dict) or not isinstance(bundle.get("statement"), dict):
            raise RuntimeArchiveExportError(f"export_stage_integrity_bundle_missing:{stage_id}")
        context = bundle["statement"].get("execution_context")
        if not isinstance(context, dict) or any(
            context.get(key) != expected
            for key, expected in {
                "run_id": metadata["run_id"],
                "workflow_id": metadata["workflow_id"],
                "stage_id": stage_id,
                "skill_id": skill_ids[index],
                "input_ref": result.get("input_ref"),
            }.items()
        ):
            raise RuntimeArchiveExportError(f"export_signed_context_mismatch:{stage_id}")
        evidence = bundle["statement"].get("evidence")
        if not isinstance(evidence, list) or not evidence:
            raise RuntimeArchiveExportError(f"export_stage_evidence_manifest_missing:{stage_id}")
        evidence_paths: set[str] = set()
        for item in evidence:
            if not isinstance(item, dict) or not isinstance(item.get("path"), str):
                raise RuntimeArchiveExportError(f"export_stage_evidence_entry_invalid:{stage_id}")
            relative_evidence = _relative(item["path"]).as_posix()
            archive_evidence = f"workflow/stages/{stage_id}/evidence/{relative_evidence}"
            if archive_evidence in evidence_paths:
                raise RuntimeArchiveExportError(f"export_duplicate_stage_evidence:{stage_id}")
            evidence_paths.add(archive_evidence)
        required_paths.update(evidence_paths)

    missing = sorted(required_paths - set(normalized))
    unexpected = sorted(set(normalized) - required_paths)
    if missing:
        raise RuntimeArchiveExportError("export_required_files_missing:" + ",".join(missing))
    if unexpected:
        raise RuntimeArchiveExportError("export_unexpected_files:" + ",".join(unexpected))

    bindings_by_archive_path: dict[str, list[dict[str, Any]]] = {}
    for binding in content_bindings:
        archive_path = f"workflow/artifacts/{binding['sha256']}"
        bindings_by_archive_path.setdefault(archive_path, []).append(binding)
    total_source_bytes = 0
    for archive_name, source_name in normalized.items():
        if "private" in archive_name.lower().split("/")[-1] or "private" in source_name.lower().split("/")[-1]:
            raise RuntimeArchiveExportError("private_key_filename_not_allowed")
        try:
            data = read_preflight_source(source_base, source_name)
        except RuntimeArchiveExportError as exc:
            if archive_name in bindings_by_archive_path:
                raise RuntimeArchiveExportError("export_content_artifact_unreadable") from exc
            raise
        total_source_bytes += len(data)
        if total_source_bytes > MAX_ARCHIVE_TOTAL_BYTES:
            raise RuntimeArchiveExportError("export_total_size_limit_exceeded")
        for binding in bindings_by_archive_path.get(archive_name, []):
            if len(data) != binding["size_bytes"]:
                raise RuntimeArchiveExportError("export_content_artifact_size_mismatch")
            if hashlib.sha256(data).hexdigest() != binding["sha256"]:
                raise RuntimeArchiveExportError("export_content_artifact_digest_mismatch")
        if any(marker in data for marker in _PRIVATE_KEY_MARKERS):
            raise RuntimeArchiveExportError("private_key_material_not_allowed")

    expected_source_digests = {
        archive_name: source_digests[source_name]
        for archive_name, source_name in normalized.items()
    }
    destination_path = Path(destination)

    def validate_packaged_file(relative: str, data: bytes) -> None:
        if any(marker in data for marker in _PRIVATE_KEY_MARKERS):
            raise RuntimeArchiveError(
                "export_packaged_private_key_material_not_allowed"
            )
        for binding in bindings_by_archive_path.get(relative, []):
            if (
                len(data) != binding["size_bytes"]
                or hashlib.sha256(data).hexdigest() != binding["sha256"]
            ):
                raise RuntimeArchiveError("export_packaged_content_artifact_mismatch")
        expected_source_digest = expected_source_digests.get(relative)
        if (
            expected_source_digest is not None
            and hashlib.sha256(data).hexdigest() != expected_source_digest
        ):
            raise RuntimeArchiveError("export_packaged_source_changed")

    try:
        return create_runtime_archive(
            source_base,
            destination_path,
            metadata,
            normalized,
            file_validator=validate_packaged_file,
        )
    except RuntimeArchiveError as exc:
        error_code = str(exc)
        if error_code.startswith("export_packaged_"):
            raise RuntimeArchiveExportError(error_code) from exc
        raise RuntimeArchiveExportError(
            "export_packaged_archive_verification_failed"
        ) from exc
    except OSError as exc:
        raise RuntimeArchiveExportError(
            "export_packaged_archive_verification_failed"
        ) from exc
