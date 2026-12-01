"""Command-line interface for portable runtime archive export and offline audit.

The CLI is a thin local wrapper around the existing archive exporter and verifier.
It never discovers source files, contacts a TSA, or authorizes runtime handoff.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path
from typing import Any, Sequence

from runtime_archive_export import create_cryptographic_runtime_archive
from safe_archive_io import SafeFileError, read_regular_file, write_regular_file
from runtime_archive_verification import verify_runtime_archive_cryptographically
from strict_json import StrictJSONError, loads_strict
from bounded_process import ProcessOutputLimitError, run_bounded_process


class RuntimeArchiveCLIError(ValueError):
    """Raised when a CLI request or host trust configuration is invalid."""


_PRIVATE_MARKERS = (
    b"-----BEGIN " + b"PRIVATE KEY-----",
    b"-----BEGIN ENCRYPTED " + b"PRIVATE KEY-----",
    b"-----BEGIN RSA " + b"PRIVATE KEY-----",
    b"-----BEGIN EC " + b"PRIVATE KEY-----",
    b"-----BEGIN DSA " + b"PRIVATE KEY-----",
    b"-----BEGIN OPENSSH " + b"PRIVATE KEY-----",
)
_EXPORT_FIELDS = {"source_root", "destination", "metadata", "files"}
_TRUST_FIELDS = {
    "history_anchor_public_key",
    "history_anchor_key_id",
    "expected_history_log_id",
    "timestamp_ca_file",
    "expected_archive_verification_policy_version",
}
_OPTIONAL_TRUST_FIELDS = {
    "timestamp_untrusted_chain_file",
    "historical_tsa_crl_file",
    "current_tsa_crl_file",
    "require_trusted_timestamps",
    "require_tsa_revocation",
    "registry_sha256",
    "timestamp_ca_sha256",
    "history_anchor_public_key_spki_sha256",
    "expected_run_id",
}


def _load_json(path: Path, label: str) -> dict[str, Any]:
    try:
        raw = read_regular_file(path.parent, path.name, max_bytes=1024 * 1024)
    except (OSError, SafeFileError) as exc:
        raise RuntimeArchiveCLIError(f"{label}_file_unavailable") from exc
    try:
        value = loads_strict(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError, StrictJSONError) as exc:
        raise RuntimeArchiveCLIError(f"{label}_file_invalid_json") from exc
    if not isinstance(value, dict):
        raise RuntimeArchiveCLIError(f"{label}_must_be_json_object")
    return value


def _resolve_path(value: Any, base: Path, label: str) -> Path:
    if not isinstance(value, str) or not value.strip():
        raise RuntimeArchiveCLIError(f"{label}_path_required")
    candidate = Path(value).expanduser()
    if not candidate.is_absolute():
        candidate = base / candidate
    if candidate.is_symlink():
        raise RuntimeArchiveCLIError(f"{label}_symlink_not_allowed")
    return candidate


def _validate_trust_file(path: Path, label: str) -> Path:
    max_bytes = 1024 * 1024 if label == "history_anchor_public_key" else 16 * 1024 * 1024
    try:
        data = read_regular_file(path.parent, path.name, max_bytes=max_bytes)
    except (OSError, SafeFileError) as exc:
        raise RuntimeArchiveCLIError(f"{label}_file_unavailable_or_unsafe") from exc
    if any(marker in data for marker in _PRIVATE_MARKERS):
        raise RuntimeArchiveCLIError(f"{label}_private_key_material_not_allowed")
    return path


def load_trust_policy(config_path: Path) -> dict[str, Any]:
    """Load independently provisioned trust roots from a verifier-host JSON file."""
    config = _load_json(config_path, "trust_config")
    unknown = set(config) - _TRUST_FIELDS - _OPTIONAL_TRUST_FIELDS
    missing = _TRUST_FIELDS - set(config)
    if missing:
        raise RuntimeArchiveCLIError("trust_config_missing_fields:" + ",".join(sorted(missing)))
    if unknown:
        raise RuntimeArchiveCLIError("trust_config_unknown_fields:" + ",".join(sorted(unknown)))
    key_id = config["history_anchor_key_id"]
    if not isinstance(key_id, str) or not key_id.strip():
        raise RuntimeArchiveCLIError("trust_config_invalid_history_anchor_key_id")
    expected_history_log_id = config["expected_history_log_id"]
    if not isinstance(expected_history_log_id, str) or not expected_history_log_id.strip():
        raise RuntimeArchiveCLIError("trust_config_invalid_expected_history_log_id")
    expected_policy_version = config["expected_archive_verification_policy_version"]
    if type(expected_policy_version) is not int or expected_policy_version not in {1, 2}:
        raise RuntimeArchiveCLIError("trust_config_invalid_expected_archive_verification_policy_version")
    expected_run_id = config.get("expected_run_id")
    if expected_run_id is not None and (
        not isinstance(expected_run_id, str) or not expected_run_id.strip()
    ):
        raise RuntimeArchiveCLIError("trust_config_invalid_expected_run_id")
    require_timestamps = config.get("require_trusted_timestamps", True)
    if not isinstance(require_timestamps, bool):
        raise RuntimeArchiveCLIError("trust_config_invalid_timestamp_policy")
    require_revocation = config.get("require_tsa_revocation", False)
    if not isinstance(require_revocation, bool):
        raise RuntimeArchiveCLIError("trust_config_invalid_tsa_revocation_policy")
    if require_revocation and not (
        config.get("historical_tsa_crl_file") and config.get("current_tsa_crl_file")
    ):
        raise RuntimeArchiveCLIError("trust_config_tsa_revocation_crls_required")
    if (config.get("historical_tsa_crl_file") is None) != (
        config.get("current_tsa_crl_file") is None
    ):
        raise RuntimeArchiveCLIError("trust_config_historical_and_current_crls_must_be_paired")

    for field in (
        "registry_sha256",
        "timestamp_ca_sha256",
        "history_anchor_public_key_spki_sha256",
    ):
        value = config.get(field)
        if value is not None and (
            not isinstance(value, str)
            or len(value) != 64
            or any(char not in "0123456789abcdef" for char in value)
        ):
            raise RuntimeArchiveCLIError(f"trust_config_invalid_sha256_pin:{field}")

    base = config_path.resolve(strict=True).parent
    policy: dict[str, Any] = {
        "history_anchor_public_key": _validate_trust_file(
            _resolve_path(config["history_anchor_public_key"], base, "history_anchor_public_key"),
            "history_anchor_public_key",
        ),
        "history_anchor_key_id": key_id,
        "expected_history_log_id": expected_history_log_id,
        "expected_archive_verification_policy_version": expected_policy_version,
        "timestamp_ca_file": _validate_trust_file(
            _resolve_path(config["timestamp_ca_file"], base, "timestamp_ca_file"),
            "timestamp_ca_file",
        ),
        "require_trusted_timestamps": require_timestamps,
        "require_tsa_revocation": require_revocation,
    }
    if expected_run_id is not None:
        policy["expected_run_id"] = expected_run_id
    for field in (
        "registry_sha256",
        "timestamp_ca_sha256",
        "history_anchor_public_key_spki_sha256",
    ):
        if field in config:
            policy[field] = config[field]
    for field in ("historical_tsa_crl_file", "current_tsa_crl_file"):
        value = config.get(field)
        if value is not None:
            policy[field] = _validate_trust_file(
                _resolve_path(value, base, field), field
            )
    chain_value = config.get("timestamp_untrusted_chain_file")
    if chain_value is not None:
        policy["timestamp_untrusted_chain_file"] = _validate_trust_file(
            _resolve_path(chain_value, base, "timestamp_untrusted_chain_file"),
            "timestamp_untrusted_chain_file",
        )
    return policy



def _read_trust_pin_input(path: Path, label: str, max_bytes: int) -> bytes:
    """Read one bounded trust input through a pinned, no-follow descriptor."""
    try:
        data = read_regular_file(path.parent, path.name, max_bytes=max_bytes)
    except (OSError, SafeFileError) as exc:
        raise RuntimeArchiveCLIError(f"{label}_file_unavailable_or_unsafe") from exc
    if any(marker in data for marker in _PRIVATE_MARKERS):
        raise RuntimeArchiveCLIError(f"{label}_private_key_material_not_allowed")
    return data


def compute_trust_pins(
    registry_file: Path, timestamp_ca_file: Path, history_anchor_public_key: Path
) -> dict[str, str]:
    """Compute v2 host pins from the exact bounded bytes supplied to each check."""
    registry_bytes = _read_trust_pin_input(registry_file, "registry", 16 * 1024 * 1024)
    tsa_bundle_bytes = _read_trust_pin_input(
        timestamp_ca_file, "timestamp_ca", 16 * 1024 * 1024
    )
    anchor_key_bytes = _read_trust_pin_input(
        history_anchor_public_key, "history_anchor_public_key", 1024 * 1024
    )
    try:
        completed = run_bounded_process(
            ["openssl", "pkey", "-pubin", "-inform", "PEM", "-outform", "DER"],
            input=anchor_key_bytes, check=False, capture_output=True, timeout=15,
        )
    except (OSError, subprocess.TimeoutExpired, ProcessOutputLimitError) as exc:
        raise RuntimeArchiveCLIError("history_anchor_spki_export_failed") from exc
    if completed.returncode != 0 or not completed.stdout:
        raise RuntimeArchiveCLIError("history_anchor_spki_export_failed")
    return {
        "registry_sha256": hashlib.sha256(registry_bytes).hexdigest(),
        "timestamp_ca_sha256": hashlib.sha256(tsa_bundle_bytes).hexdigest(),
        "history_anchor_public_key_spki_sha256": hashlib.sha256(
            completed.stdout
        ).hexdigest(),
    }



def export_from_request(request_path: Path) -> dict[str, Any]:
    request = _load_json(request_path, "export_request")
    if set(request) != _EXPORT_FIELDS:
        missing = _EXPORT_FIELDS - set(request)
        unknown = set(request) - _EXPORT_FIELDS
        if missing:
            raise RuntimeArchiveCLIError("export_request_missing_fields:" + ",".join(sorted(missing)))
        raise RuntimeArchiveCLIError("export_request_unknown_fields:" + ",".join(sorted(unknown)))
    base = request_path.resolve(strict=True).parent
    source_root = _resolve_path(request["source_root"], base, "source_root")
    destination = _resolve_path(request["destination"], base, "destination")
    if not isinstance(request["metadata"], dict) or not isinstance(request["files"], dict):
        raise RuntimeArchiveCLIError("export_request_metadata_and_files_must_be_objects")
    return create_cryptographic_runtime_archive(
        source_root, destination, request["metadata"], request["files"]
    )


def verify_archive(
    archive_path: Path, trust_config_path: Path
) -> dict[str, Any]:
    policy = load_trust_policy(trust_config_path)
    return verify_runtime_archive_cryptographically(archive_path, policy)


def _write_report(report: dict[str, Any], output: Path | None) -> None:
    rendered = json.dumps(report, sort_keys=True, indent=2, ensure_ascii=False) + "\n"
    if output is None:
        sys.stdout.write(rendered)
        return
    # Parent directories must already exist; creating them through a path that
    # contains symlinked ancestors could mutate an unintended location.
    try:
        write_regular_file(
            output.parent,
            output.name,
            rendered.encode("utf-8"),
            overwrite=False,
        )
    except FileExistsError as exc:
        raise RuntimeArchiveCLIError("report_destination_already_exists") from exc
    except SafeFileError as exc:
        raise RuntimeArchiveCLIError("report_destination_unavailable_or_unsafe") from exc


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="runtime-archive",
        description="Export or independently verify portable runtime evidence archives.",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    export_parser = commands.add_parser("export", help="create an archive from an explicit file map")
    export_parser.add_argument("--request", required=True, type=Path, help="JSON export request")
    export_parser.add_argument("--report", type=Path, help="write the package report to a new JSON file")
    pins_parser = commands.add_parser(
        "pins", help="compute version-2 trust pins from independently provisioned files"
    )
    pins_parser.add_argument("--registry-file", required=True, type=Path, help="trusted registry.json copy")
    pins_parser.add_argument("--timestamp-ca-file", required=True, type=Path, help="host TSA trust bundle")
    pins_parser.add_argument("--history-anchor-public-key", required=True, type=Path, help="host history-anchor public key")
    verify_parser = commands.add_parser("verify", help="perform offline cryptographic audit")
    verify_parser.add_argument("--archive", required=True, type=Path, help="archive directory")
    verify_parser.add_argument("--trust-config", required=True, type=Path, help="host trust-root JSON")
    verify_parser.add_argument("--report", type=Path, help="write the audit report to a new JSON file")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "export":
            report = export_from_request(args.request)
        elif args.command == "pins":
            report = compute_trust_pins(
                args.registry_file, args.timestamp_ca_file,
                args.history_anchor_public_key,
            )
        else:
            report = verify_archive(args.archive, args.trust_config)
        _write_report(report, args.report)
    except (OSError, RuntimeArchiveCLIError, ValueError) as exc:
        print(f"runtime-archive: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
