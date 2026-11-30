"""Cryptographic integrity checks for artifact provenance bundles.

Uses OpenSSL Ed25519 through fixed-argument subprocess calls; no shell is used.
Trust is anchored only by the public key and key ID supplied by host policy.
"""
from __future__ import annotations

import base64
import hashlib
import json
import re
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from safe_archive_io import (
    MAX_PATH_COMPONENT_BYTES,
    MAX_PATH_COMPONENTS,
    MAX_RELATIVE_PATH_BYTES,
    SafeFileError,
    read_regular_file,
)


class IntegrityVerificationError(ValueError):
    """Raised when an artifact integrity bundle cannot be trusted."""


def _validate_json_tree(value: Any) -> None:
    """Reject Python values that JSON would silently coerce or reinterpret."""
    if isinstance(value, dict):
        for key, child in value.items():
            if not isinstance(key, str):
                raise IntegrityVerificationError("canonical_json_object_keys_must_be_strings")
            _validate_json_tree(child)
    elif isinstance(value, list):
        for child in value:
            _validate_json_tree(child)
    elif value is None or isinstance(value, (str, bool, int, float)):
        return
    else:
        raise IntegrityVerificationError("value_is_not_json_data")


def canonical_json_bytes(value: Any) -> bytes:
    """Return deterministic JSON bytes without Python-specific key coercion."""
    _validate_json_tree(value)
    try:
        return json.dumps(
            value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
            allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise IntegrityVerificationError("value_is_not_canonical_json") from exc


def sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _safe_evidence_file(root: Path, relative: str) -> Path:
    if not isinstance(relative, str) or not relative.strip():
        raise IntegrityVerificationError("evidence_path_required")
    if (
        len(relative) > MAX_RELATIVE_PATH_BYTES
        or any(0xD800 <= ord(char) <= 0xDFFF for char in relative)
    ):
        raise IntegrityVerificationError("evidence_path_must_be_relative_and_confined")
    rel = Path(relative)
    if (
        rel.is_absolute() or ".." in rel.parts
        or len(rel.parts) > MAX_PATH_COMPONENTS
        or any(len(part) > MAX_PATH_COMPONENT_BYTES for part in rel.parts)
    ):
        raise IntegrityVerificationError("evidence_path_must_be_relative_and_confined")
    base = root.resolve(strict=True)
    candidate = base / rel
    current = base
    for part in rel.parts:
        current = current / part
        if current.is_symlink():
            raise IntegrityVerificationError("evidence_symlink_not_allowed")
    try:
        resolved = candidate.resolve(strict=True)
        resolved.relative_to(base)
    except (OSError, ValueError) as exc:
        raise IntegrityVerificationError("evidence_file_missing_or_outside_root") from exc
    if not resolved.is_file():
        raise IntegrityVerificationError("evidence_reference_is_not_a_file")
    return resolved


def _parse_aware_time(value: Any, field: str) -> datetime:
    if not isinstance(value, str) or not value:
        raise IntegrityVerificationError(f"invalid_{field}")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise IntegrityVerificationError(f"invalid_{field}") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise IntegrityVerificationError(f"{field}_must_include_timezone")
    return parsed


def _validate_execution_context(
    statement: dict[str, Any],
    expected: dict[str, str],
    max_age_seconds: int,
    now: datetime | None,
) -> dict[str, Any]:
    context = statement.get("execution_context")
    if not isinstance(expected, dict) or set(expected) != {
        "run_id", "workflow_id", "stage_id", "skill_id", "input_ref"
    }:
        raise IntegrityVerificationError("invalid_expected_execution_context_fields")
    if not isinstance(context, dict):
        raise IntegrityVerificationError("signed_execution_context_required")
    required = {"run_id", "workflow_id", "stage_id", "skill_id", "input_ref", "issued_at", "expires_at"}
    if set(context) != required:
        raise IntegrityVerificationError("invalid_signed_execution_context_fields")
    for key, value in expected.items():
        if not isinstance(value, str) or not value or context.get(key) != value:
            raise IntegrityVerificationError(f"signed_execution_context_mismatch:{key}")
    issued = _parse_aware_time(context.get("issued_at"), "issued_at")
    expires = _parse_aware_time(context.get("expires_at"), "expires_at")
    if expires <= issued:
        raise IntegrityVerificationError("invalid_execution_context_expiry")
    if not isinstance(max_age_seconds, int) or isinstance(max_age_seconds, bool) or not 1 <= max_age_seconds <= 86400:
        raise IntegrityVerificationError("invalid_max_signature_age_seconds")
    if (expires - issued).total_seconds() > max_age_seconds:
        raise IntegrityVerificationError("execution_context_ttl_exceeds_policy")
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None or current.utcoffset() is None:
        raise IntegrityVerificationError("verification_time_must_include_timezone")
    if issued > current:
        raise IntegrityVerificationError("signature_issued_in_future")
    if current >= expires:
        raise IntegrityVerificationError("signed_execution_context_expired")
    if (current - issued).total_seconds() > max_age_seconds:
        raise IntegrityVerificationError("signed_execution_context_too_old")
    return context


def verify_integrity_bundle(
    envelope: dict[str, Any],
    bundle: dict[str, Any],
    trusted_public_key: Path | bytes,
    trusted_key_id: str,
    evidence_root: Path,
    expected_execution_context: dict[str, str] | None = None,
    max_age_seconds: int = 900,
    now: datetime | None = None,
    timestamp_response: Path | None = None,
    timestamp_ca_file: Path | None = None,
    timestamp_untrusted_chain_file: Path | None = None,
    require_trusted_timestamp: bool = False,
    historical_tsa_crl_file: Path | None = None,
    current_tsa_crl_file: Path | None = None,
    require_tsa_revocation: bool = False,
) -> dict[str, Any]:
    """Verify payload/evidence hashes, Ed25519 signature, and optional RFC 3161 time proof."""
    if not isinstance(envelope, dict) or not isinstance(bundle, dict):
        raise IntegrityVerificationError("envelope_and_bundle_must_be_objects")
    if not isinstance(require_trusted_timestamp, bool):
        raise IntegrityVerificationError("invalid_require_trusted_timestamp_policy")
    if not isinstance(require_tsa_revocation, bool):
        raise IntegrityVerificationError("invalid_require_tsa_revocation_policy")
    if (historical_tsa_crl_file is None) != (current_tsa_crl_file is None):
        raise IntegrityVerificationError("historical_and_current_tsa_crls_must_be_supplied_together")
    if require_tsa_revocation and historical_tsa_crl_file is None:
        raise IntegrityVerificationError("tsa_revocation_crls_required")
    if require_tsa_revocation and not require_trusted_timestamp:
        raise IntegrityVerificationError("tsa_revocation_requires_trusted_timestamp")
    timestamp_paths_supplied = timestamp_response is not None or timestamp_ca_file is not None
    if timestamp_paths_supplied and (timestamp_response is None or timestamp_ca_file is None):
        raise IntegrityVerificationError("timestamp_response_and_ca_must_be_supplied_together")
    if require_trusted_timestamp and not timestamp_paths_supplied:
        raise IntegrityVerificationError("trusted_timestamp_required")
    if timestamp_untrusted_chain_file is not None and not timestamp_paths_supplied:
        raise IntegrityVerificationError("timestamp_chain_requires_timestamp_response")
    if (historical_tsa_crl_file is not None or current_tsa_crl_file is not None) and not timestamp_paths_supplied:
        raise IntegrityVerificationError("tsa_crls_require_timestamp_response")
    if not trusted_key_id or bundle.get("key_id") != trusted_key_id:
        raise IntegrityVerificationError("untrusted_signing_key_id")
    if bundle.get("algorithm") != "Ed25519":
        raise IntegrityVerificationError("unsupported_signature_algorithm")
    statement = bundle.get("statement")
    if not isinstance(statement, dict) or statement.get("statement_version") not in {"1.0", "1.1"}:
        raise IntegrityVerificationError("invalid_integrity_statement")
    if expected_execution_context is not None:
        if statement.get("statement_version") != "1.1":
            raise IntegrityVerificationError("signed_execution_context_required")
        execution_context = _validate_execution_context(
            statement, expected_execution_context, max_age_seconds, now
        )
    else:
        execution_context = None

    envelope_digest = sha256_bytes(canonical_json_bytes(envelope))
    if statement.get("envelope_sha256") != envelope_digest:
        raise IntegrityVerificationError("artifact_envelope_digest_mismatch")

    payload_digest = envelope.get("payload_sha256")
    if payload_digest is not None:
        actual_payload_digest = sha256_bytes(canonical_json_bytes(envelope.get("payload")))
        if payload_digest != actual_payload_digest:
            raise IntegrityVerificationError("payload_digest_mismatch")

    evidence = statement.get("evidence")
    refs = envelope.get("evidence")
    if not isinstance(evidence, list) or not isinstance(refs, list):
        raise IntegrityVerificationError("evidence_manifest_must_be_arrays")
    if any(not isinstance(ref, str) or not ref.strip() for ref in refs):
        raise IntegrityVerificationError("envelope_evidence_refs_must_be_nonempty_strings")
    if len(set(refs)) != len(refs):
        raise IntegrityVerificationError("duplicate_envelope_evidence_reference")
    manifest_refs: list[str] = []
    for item in evidence:
        if not isinstance(item, dict):
            raise IntegrityVerificationError("evidence_manifest_entry_must_be_object")
        if set(item) != {"ref", "path", "sha256"}:
            raise IntegrityVerificationError("invalid_evidence_manifest_entry_fields")
        ref = item.get("ref")
        relative_path = item.get("path")
        digest = item.get("sha256")
        if not isinstance(ref, str) or not ref.strip():
            raise IntegrityVerificationError("evidence_manifest_reference_required")
        if not isinstance(relative_path, str) or not relative_path.strip():
            raise IntegrityVerificationError("evidence_path_required")
        if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise IntegrityVerificationError("invalid_evidence_sha256")
        manifest_refs.append(ref)
    if len(set(manifest_refs)) != len(manifest_refs):
        raise IntegrityVerificationError("duplicate_evidence_manifest_reference")
    if set(manifest_refs) != set(refs) or len(manifest_refs) != len(refs):
        raise IntegrityVerificationError("evidence_reference_set_mismatch")

    root = evidence_root.resolve(strict=True)
    verified_evidence: list[str] = []
    for item in evidence:
        relative_path = item["path"]
        # Preserve stable validation errors while the actual read is performed
        # through the descriptor-pinned helper (never reopen the validated path).
        if (
            len(relative_path) > MAX_RELATIVE_PATH_BYTES
            or any(0xD800 <= ord(char) <= 0xDFFF for char in relative_path)
        ):
            raise IntegrityVerificationError("evidence_path_must_be_relative_and_confined")
        relative = Path(relative_path)
        if (
            relative.is_absolute() or ".." in relative.parts
            or len(relative.parts) > MAX_PATH_COMPONENTS
            or any(len(part) > MAX_PATH_COMPONENT_BYTES for part in relative.parts)
        ):
            raise IntegrityVerificationError("evidence_path_must_be_relative_and_confined")
        try:
            evidence_bytes = read_regular_file(root, relative_path)
        except SafeFileError as exc:
            if isinstance(exc.__cause__, FileNotFoundError):
                raise IntegrityVerificationError(
                    "evidence_file_missing_or_outside_root"
                ) from exc
            raise IntegrityVerificationError("evidence_file_missing_or_unsafe") from exc
        except OSError as exc:
            raise IntegrityVerificationError("evidence_file_missing_or_unsafe") from exc
        actual = sha256_bytes(evidence_bytes)
        if item["sha256"] != actual:
            raise IntegrityVerificationError("evidence_digest_mismatch")
        verified_evidence.append(item["ref"])

    signature_text = bundle.get("signature")
    if not isinstance(signature_text, str) or not signature_text:
        raise IntegrityVerificationError("signature_required")
    try:
        signature = base64.b64decode(signature_text, validate=True)
    except ValueError as exc:
        raise IntegrityVerificationError("signature_is_not_valid_base64") from exc
    try:
        if isinstance(trusted_public_key, bytes):
            public_key_bytes = trusted_public_key
        elif isinstance(trusted_public_key, Path):
            public_key_bytes = read_regular_file(
                trusted_public_key.parent, trusted_public_key.name,
                max_bytes=1024 * 1024,
            )
        else:
            raise IntegrityVerificationError("trusted_public_key_unavailable")
    except (OSError, SafeFileError, AttributeError) as exc:
        raise IntegrityVerificationError("trusted_public_key_unavailable") from exc

    with tempfile.TemporaryDirectory(prefix="artifact-integrity-") as temp_dir:
        statement_path = Path(temp_dir) / "statement.json"
        signature_path = Path(temp_dir) / "statement.sig"
        public_key_path = Path(temp_dir) / "trusted-public-key.pem"
        statement_path.write_bytes(canonical_json_bytes(statement))
        signature_path.write_bytes(signature)
        public_key_path.write_bytes(public_key_bytes)
        try:
            completed = subprocess.run(
                [
                    "openssl", "pkeyutl", "-verify", "-pubin", "-inkey",
                    str(public_key_path), "-rawin", "-in", str(statement_path),
                    "-sigfile", str(signature_path),
                ],
                check=False, capture_output=True, text=True, timeout=15,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise IntegrityVerificationError("openssl_verification_unavailable") from exc
        if completed.returncode != 0:
            raise IntegrityVerificationError("signature_verification_failed")

    timestamp_report: dict[str, str] | None = None
    if timestamp_response is not None and timestamp_ca_file is not None:
        try:
            # Local import avoids a module cycle: trust_registry_history shares
            # canonical JSON helpers from this module.
            from trust_registry_history import verify_rfc3161_timestamp

            timestamp_report = verify_rfc3161_timestamp(
                signature,
                timestamp_response,
                timestamp_ca_file,
                timestamp_untrusted_chain_file,
                historical_tsa_crl_file,
                current_tsa_crl_file,
                require_tsa_revocation,
                now,
            )
        except (OSError, ValueError) as exc:
            raise IntegrityVerificationError("trusted_timestamp_verification_failed") from exc
        generation_time = _parse_aware_time(
            timestamp_report.get("gen_time"), "timestamp_gen_time"
        )
        verification_time = now or datetime.now(timezone.utc)
        if verification_time.tzinfo is None or verification_time.utcoffset() is None:
            raise IntegrityVerificationError("verification_time_must_include_timezone")
        if generation_time > verification_time:
            raise IntegrityVerificationError("trusted_timestamp_from_future")
        if statement.get("statement_version") == "1.1":
            signed_context = statement.get("execution_context")
            required_context_fields = {
                "run_id", "workflow_id", "stage_id", "skill_id",
                "input_ref", "issued_at", "expires_at",
            }
            if not isinstance(signed_context, dict) or set(signed_context) != required_context_fields:
                raise IntegrityVerificationError("trusted_timestamp_requires_valid_execution_context")
            issued_at = _parse_aware_time(signed_context.get("issued_at"), "issued_at")
            expires_at = _parse_aware_time(signed_context.get("expires_at"), "expires_at")
            if expires_at <= issued_at:
                raise IntegrityVerificationError("invalid_execution_context_expiry")
            if generation_time < issued_at or generation_time >= expires_at:
                raise IntegrityVerificationError("trusted_timestamp_outside_execution_context_window")

    return {
        "status": "verified",
        "algorithm": "Ed25519",
        "key_id": trusted_key_id,
        "envelope_sha256": envelope_digest,
        "verified_evidence": verified_evidence,
        "execution_context": execution_context,
        "trusted_timestamp": timestamp_report,
        "replay_protection": "run_stage_bound_and_time_limited" if execution_context else "not_enabled",
        "limitations": [
            "The public key is trusted only because the host supplied it through policy.",
            "A valid signature proves integrity and key possession, not that evidence is truthful.",
            "The verifier does not establish real-world producer identity or the correctness of payload claims.",
        ],
    }
