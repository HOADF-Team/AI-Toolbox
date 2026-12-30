"""Create Ed25519 integrity bundles using host-managed signing keys.

The helper never generates, stores, or exports private keys. Key custody and registry
distribution remain responsibilities of the host runtime.
"""
from __future__ import annotations

import base64
import hashlib
import os
import re
import subprocess
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from artifact_integrity import IntegrityVerificationError, canonical_json_bytes, sha256_bytes
from safe_archive_io import SafeFileError, _open_root_directory, read_regular_file
from bounded_process import ProcessOutputLimitError, run_bounded_process
from trust_registry import TrustRegistryError, public_key_fingerprint

_KEY_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")


def _confined_evidence_file(root: Path, relative: str) -> Path:
    if not isinstance(relative, str) or not relative.strip():
        raise IntegrityVerificationError("evidence_path_required")
    rel = Path(relative)
    if rel.is_absolute() or ".." in rel.parts:
        raise IntegrityVerificationError("evidence_path_must_be_relative_and_confined")
    base = root.resolve(strict=True)
    current = base
    for part in rel.parts:
        current = current / part
        if current.is_symlink():
            raise IntegrityVerificationError("evidence_symlink_not_allowed")
    try:
        path = (base / rel).resolve(strict=True)
        path.relative_to(base)
    except (OSError, ValueError) as exc:
        raise IntegrityVerificationError("evidence_file_missing_or_outside_root") from exc
    if not path.is_file():
        raise IntegrityVerificationError("evidence_reference_is_not_a_file")
    return path


def _read_signing_private_key(path: Path) -> bytes:
    """Read one bounded private-key file through a pinned no-follow descriptor."""
    if not isinstance(path, Path):
        raise IntegrityVerificationError("signing_private_key_unavailable_or_unsafe")
    try:
        return read_regular_file(
            path.parent,
            path.name,
            max_bytes=1024 * 1024,
            require_private_permissions=True,
        )
    except SafeFileError as exc:
        if str(exc) == "file_permissions_too_open":
            raise IntegrityVerificationError(
                "signing_private_key_permissions_too_open"
            ) from exc
        raise IntegrityVerificationError(
            "signing_private_key_unavailable_or_unsafe"
        ) from exc
    except OSError as exc:
        raise IntegrityVerificationError(
            "signing_private_key_unavailable_or_unsafe"
        ) from exc


def _write_private_key_snapshot(path: Path, key_bytes: bytes | bytearray) -> None:
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    descriptor = os.open(path, flags, 0o600)
    try:
        view = memoryview(key_bytes)
        while view:
            written = os.write(descriptor, view)
            if written <= 0:
                raise IntegrityVerificationError("signing_private_key_snapshot_failed")
            view = view[written:]
    except OSError as exc:
        raise IntegrityVerificationError("signing_private_key_snapshot_failed") from exc
    finally:
        os.close(descriptor)


def _private_key_matches_registry(
    private_key_snapshot: Path,
    trusted_public_key: Path | bytes,
    expected_fingerprint: str,
) -> None:
    try:
        derived = run_bounded_process(
            ["openssl", "pkey", "-in", str(private_key_snapshot), "-pubout", "-outform", "DER"],
            check=True, capture_output=True, timeout=15,
        ).stdout
        trusted_fingerprint = public_key_fingerprint(trusted_public_key)
    except (OSError, subprocess.SubprocessError, TrustRegistryError, ProcessOutputLimitError) as exc:
        raise IntegrityVerificationError("signing_key_validation_unavailable") from exc
    if hashlib.sha256(derived).hexdigest() != expected_fingerprint:
        raise IntegrityVerificationError("signing_private_key_does_not_match_registered_key")
    if trusted_fingerprint != expected_fingerprint:
        raise IntegrityVerificationError("registered_public_key_fingerprint_mismatch")


def _read_ed25519_signature(path: Path) -> bytes:
    """Read an exact-size Ed25519 signature from a pinned regular file."""
    try:
        signature = read_regular_file(path.parent, path.name, max_bytes=64)
    except (OSError, SafeFileError) as exc:
        raise IntegrityVerificationError("openssl_signature_output_invalid") from exc
    if len(signature) != 64:
        raise IntegrityVerificationError("openssl_signature_output_invalid")
    return signature


def create_integrity_bundle(
    envelope: dict[str, Any],
    key_id: str,
    private_key: Path,
    trusted_public_key: Path | bytes,
    expected_public_key_sha256: str,
    evidence_root: Path,
    evidence_paths: dict[str, str],
    execution_context: dict[str, str] | None = None,
    ttl_seconds: int = 900,
) -> dict[str, Any]:
    """Build a signed bundle; callers must resolve the key through host trust policy first."""
    if not isinstance(envelope, dict):
        raise IntegrityVerificationError("envelope_must_be_object")
    if not isinstance(key_id, str) or not _KEY_ID.fullmatch(key_id):
        raise IntegrityVerificationError("invalid_key_id")
    if not isinstance(expected_public_key_sha256, str) or not re.fullmatch(
        r"[0-9a-f]{64}", expected_public_key_sha256
    ):
        raise IntegrityVerificationError("invalid_expected_public_key_fingerprint")
    refs = envelope.get("evidence")
    if not isinstance(refs, list) or any(not isinstance(ref, str) or not ref for ref in refs):
        raise IntegrityVerificationError("envelope_evidence_refs_must_be_strings")
    if len(set(refs)) != len(refs):
        raise IntegrityVerificationError("duplicate_envelope_evidence_reference")
    if not isinstance(evidence_paths, dict) or set(evidence_paths) != set(refs):
        raise IntegrityVerificationError("evidence_paths_must_match_envelope_refs_exactly")

    try:
        root = evidence_root.resolve(strict=True)
        evidence_root_fd = _open_root_directory(
            root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        )
    except (OSError, SafeFileError) as exc:
        raise IntegrityVerificationError("evidence_root_unavailable_or_unsafe") from exc
    manifest: list[dict[str, str]] = []
    try:
        for ref in refs:
            relative_path = evidence_paths[ref]
            _confined_evidence_file(root, relative_path)
            try:
                # Read from the already-open root object. A later replacement
                # of the textual evidence_root path cannot redirect this read.
                evidence_bytes = read_regular_file(evidence_root_fd, relative_path)
            except (OSError, SafeFileError) as exc:
                raise IntegrityVerificationError("evidence_file_missing_or_unsafe") from exc
            manifest.append({
                "ref": ref,
                "path": relative_path,
                "sha256": sha256_bytes(evidence_bytes),
            })
    finally:
        os.close(evidence_root_fd)

    statement: dict[str, Any] = {
        "statement_version": "1.0",
        "envelope_sha256": sha256_bytes(canonical_json_bytes(envelope)),
        "evidence": manifest,
    }
    if execution_context is not None:
        required_context = {"run_id", "workflow_id", "stage_id", "skill_id", "input_ref"}
        if not isinstance(execution_context, dict) or set(execution_context) != required_context:
            raise IntegrityVerificationError("invalid_execution_context_fields")
        if any(not isinstance(value, str) or not value.strip() for value in execution_context.values()):
            raise IntegrityVerificationError("execution_context_values_must_be_nonempty_strings")
        if not isinstance(ttl_seconds, int) or isinstance(ttl_seconds, bool) or not 1 <= ttl_seconds <= 86400:
            raise IntegrityVerificationError("invalid_execution_context_ttl_seconds")
        # RFC 3161 genTime is commonly second-precision; normalize the
        # signed lower bound so a same-clock TSA token is not rejected for
        # fractional-second truncation.
        issued = datetime.now(timezone.utc).replace(microsecond=0)
        expires = issued + timedelta(seconds=ttl_seconds)
        statement["statement_version"] = "1.1"
        statement["execution_context"] = {
            **execution_context,
            "issued_at": issued.isoformat().replace("+00:00", "Z"),
            "expires_at": expires.isoformat().replace("+00:00", "Z"),
        }
    # Read the secret only after all envelope, evidence and execution-context
    # validation has completed. Keep a mutable working copy so it can be
    # overwritten deterministically when this function releases it.
    private_key_buffer = bytearray(_read_signing_private_key(private_key))
    try:
        with tempfile.TemporaryDirectory(prefix="artifact-signing-") as temp_dir:
            private_key_snapshot = Path(temp_dir) / "signing-key.pem"
            statement_path = Path(temp_dir) / "statement.json"
            signature_path = Path(temp_dir) / "statement.sig"
            _write_private_key_snapshot(private_key_snapshot, private_key_buffer)
            # OpenSSL uses the protected file snapshot; the Python buffer is
            # no longer needed and is cleared before launching the subprocess.
            private_key_buffer[:] = b"\\x00" * len(private_key_buffer)
            _private_key_matches_registry(
                private_key_snapshot, trusted_public_key, expected_public_key_sha256
            )
            statement_path.write_bytes(canonical_json_bytes(statement))
            try:
                run_bounded_process(
                    [
                        "openssl", "pkeyutl", "-sign", "-inkey", str(private_key_snapshot),
                        "-rawin", "-in", str(statement_path), "-out", str(signature_path),
                    ],
                    check=True, capture_output=True, timeout=15,
                )
            except (OSError, subprocess.SubprocessError, ProcessOutputLimitError) as exc:
                raise IntegrityVerificationError("openssl_signing_unavailable_or_failed") from exc
            signature_bytes = _read_ed25519_signature(signature_path)
            signature = base64.b64encode(signature_bytes).decode("ascii")
    finally:
        # Also cover snapshot-write failures, OpenSSL failures and interruption.
        private_key_buffer[:] = b"\\x00" * len(private_key_buffer)

    return {
        "bundle_version": "1.0",
        "algorithm": "Ed25519",
        "key_id": key_id,
        "statement": statement,
        "signature": signature,
    }
