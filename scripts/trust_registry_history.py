"""Tamper-evident hash-chain records for host-managed signing-key lifecycle events.

The chain detects edits relative to an independently retained checkpoint. It is not
immutable storage and cannot authenticate a checkpoint kept beside the editable log.
"""
from __future__ import annotations

import base64
import binascii
import re
from email.utils import parsedate_to_datetime
import subprocess
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from artifact_integrity import canonical_json_bytes, sha256_bytes
from bounded_process import ProcessOutputLimitError, run_bounded_process
from safe_archive_io import SafeFileError, read_regular_file

GENESIS_HASH = "0" * 64

MAX_TSA_TRUST_FILE_BYTES = 16 * 1024 * 1024
MAX_TSA_CHAIN_BYTES = 32 * 1024 * 1024
MAX_TSA_CERTIFICATE_BLOCKS = 64
MAX_TSA_CRL_BLOCKS = 32
# Bound attacker-controlled ASN.1 OID work before building arbitrary-precision integers.
MAX_DER_OID_CONTENT_BYTES = 256
MAX_DER_OID_ARC_BYTES = 32


def _extract_pem_blocks(data: bytes, label: str, error_code: str) -> list[bytes]:
    """Extract complete PEM blocks and reject malformed matching boundaries or Base64."""
    begin = f"-----BEGIN {label}-----".encode("ascii")
    end = f"-----END {label}-----".encode("ascii")
    pattern = re.escape(begin) + rb"(.*?)" + re.escape(end)
    matches = list(re.finditer(pattern, data, re.DOTALL))
    if data.count(begin) != len(matches) or data.count(end) != len(matches):
        raise RegistryHistoryError(error_code)
    blocks = [match.group(0) for match in matches]
    for block in blocks:
        body = b"".join(block.splitlines()[1:-1])
        try:
            if not body:
                raise ValueError("empty PEM body")
            base64.b64decode(body, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise RegistryHistoryError(error_code) from exc
    return blocks


def _enforce_pem_block_limit(
    blocks: list[bytes], max_blocks: int, error_code: str
) -> list[bytes]:
    """Reject oversized PEM bundles before per-object cryptographic processing."""
    if len(blocks) > max_blocks:
        raise RegistryHistoryError(error_code)
    return blocks


def _read_bounded_file(path: Path, max_bytes: int, error_code: str) -> bytes:
    """Read a regular file through a pinned descriptor with an explicit size cap."""
    try:
        return read_regular_file(path.parent, path.name, max_bytes=max_bytes)
    except (OSError, SafeFileError) as exc:
        raise RegistryHistoryError(error_code) from exc


_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_ACTIONS = {"key_added", "key_retired", "key_revoked", "key_rotated"}


class RegistryHistoryError(ValueError):
    """Raised when a registry lifecycle history fails validation."""

MAX_OPENSSL_OUTPUT_BYTES = 1024 * 1024


def _run_bounded_process(
    command: list[str],
    *,
    check: bool = False,
    capture_output: bool = True,
    text: bool = True,
    timeout: float = 20,
) -> subprocess.CompletedProcess:
    """Run OpenSSL with bounded output and guaranteed pipe cleanup."""
    try:
        return run_bounded_process(
            command,
            check=check,
            capture_output=capture_output,
            text=text,
            timeout=timeout,
            max_output_bytes=MAX_OPENSSL_OUTPUT_BYTES,
        )
    except ProcessOutputLimitError as exc:
        raise RegistryHistoryError("openssl_output_limit_exceeded") from exc



def _read_der_tlv(data: bytes, offset: int) -> tuple[int, int, int]:
    """Read one bounded, definite-length DER TLV and return tag/content bounds."""
    if offset < 0 or offset + 2 > len(data):
        raise ValueError("truncated DER tag or length")
    tag = data[offset]
    if tag & 0x1F == 0x1F:
        raise ValueError("high-tag-number DER form is unsupported")
    first_length = data[offset + 1]
    content_start = offset + 2
    if first_length < 0x80:
        length = first_length
    else:
        length_octets = first_length & 0x7F
        if (
            length_octets == 0
            or length_octets > 4
            or content_start + length_octets > len(data)
            or data[content_start] == 0
        ):
            raise ValueError("invalid DER length")
        length = int.from_bytes(data[content_start:content_start + length_octets], "big")
        if length < 0x80:
            raise ValueError("non-minimal DER length")
        content_start += length_octets
    content_end = content_start + length
    if content_end > len(data):
        raise ValueError("truncated DER value")
    return tag, content_start, content_end


def _decode_der_oid(data: bytes, start: int, end: int) -> str:
    """Decode one minimally encoded DER OBJECT IDENTIFIER within strict work bounds."""
    if start >= end:
        raise ValueError("empty OBJECT IDENTIFIER")
    if end - start > MAX_DER_OID_CONTENT_BYTES:
        raise ValueError("OBJECT IDENTIFIER exceeds size limit")
    values: list[int] = []
    value = 0
    arc_octets = 0
    at_arc_start = True
    for octet in data[start:end]:
        arc_octets += 1
        if arc_octets > MAX_DER_OID_ARC_BYTES:
            raise ValueError("OBJECT IDENTIFIER arc exceeds size limit")
        if at_arc_start and octet == 0x80:
            raise ValueError("non-minimal OBJECT IDENTIFIER arc")
        value = (value << 7) | (octet & 0x7F)
        if octet & 0x80:
            at_arc_start = False
            continue
        values.append(value)
        value = 0
        arc_octets = 0
        at_arc_start = True
    if not at_arc_start:
        raise ValueError("truncated OBJECT IDENTIFIER arc")
    if not values:
        raise ValueError("empty OBJECT IDENTIFIER")
    first = values.pop(0)
    if first < 40:
        arcs = [0, first]
    elif first < 80:
        arcs = [1, first - 40]
    else:
        arcs = [2, first - 80]
    arcs.extend(values)
    return ".".join(str(arc) for arc in arcs)


def _algorithm_identifier_parts(
    der: bytes, start: int, end: int
) -> tuple[str, int]:
    """Return an AlgorithmIdentifier OID and the first byte after its OID."""
    tag, content_start, content_end = _read_der_tlv(der, start)
    if tag != 0x30 or content_end != end:
        raise ValueError("invalid AlgorithmIdentifier")
    oid_tag, oid_start, oid_end = _read_der_tlv(der, content_start)
    if oid_tag != 0x06 or oid_end > content_end:
        raise ValueError("missing AlgorithmIdentifier OID")
    return _decode_der_oid(der, oid_start, oid_end), oid_end


_WEAK_CRL_SIGNATURE_OIDS = {
    "1.2.840.113549.1.1.2",  # md2WithRSAEncryption
    "1.2.840.113549.1.1.4",  # md5WithRSAEncryption
    "1.2.840.113549.1.1.5",  # sha1WithRSAEncryption
    "1.3.14.3.2.29",         # sha1WithRSA (OIW)
    "1.2.840.10040.4.3",     # dsa-with-sha1
    "1.2.840.10045.4.1",     # ecdsa-with-SHA1
}
_WEAK_HASH_OIDS = {
    "1.2.840.113549.2.2",    # MD2
    "1.2.840.113549.2.5",    # MD5
    "1.3.14.3.2.26",         # SHA-1
}
_RSASSA_PSS_OID = "1.2.840.113549.1.1.10"


def _decode_der_nonnegative_integer(data: bytes, start: int, end: int) -> int:
    """Decode a minimally encoded, non-negative DER INTEGER."""
    if start >= end:
        raise ValueError("empty RSASSA-PSS INTEGER")
    content = data[start:end]
    if content[0] & 0x80:
        raise ValueError("negative RSASSA-PSS INTEGER")
    if len(content) > 1 and content[0] == 0 and not content[1] & 0x80:
        raise ValueError("non-minimal RSASSA-PSS INTEGER")
    return int.from_bytes(content, "big")


def _pss_hash_algorithm_oids(
    der: bytes, params_start: int, algorithm_end: int
) -> tuple[str, str]:
    """Validate RFC 4055 PSS parameters and return message/MGF1 hash OIDs."""
    sha1_oid = "1.3.14.3.2.26"
    mgf1_oid = "1.2.840.113549.1.1.8"
    if params_start >= algorithm_end:
        return sha1_oid, sha1_oid
    params_tag, params_content_start, params_content_end = _read_der_tlv(
        der, params_start
    )
    if params_tag != 0x30 or params_content_end != algorithm_end:
        raise ValueError("invalid RSASSA-PSS parameters")
    message_hash_oid = sha1_oid
    mgf_hash_oid = sha1_oid
    seen: set[int] = set()
    tag_order = {0xA0: 0, 0xA1: 1, 0xA2: 2, 0xA3: 3}
    previous_tag_number = -1
    offset = params_content_start
    while offset < params_content_end:
        tag, field_start, field_end = _read_der_tlv(der, offset)
        tag_number = tag_order.get(tag)
        if tag_number is None or tag in seen or tag_number <= previous_tag_number:
            raise ValueError("invalid or duplicate RSASSA-PSS parameter")
        seen.add(tag)
        previous_tag_number = tag_number
        if tag == 0xA0:
            message_hash_oid, hash_params_start = _algorithm_identifier_parts(
                der, field_start, field_end
            )
            if hash_params_start < field_end:
                null_tag, null_start, null_end = _read_der_tlv(der, hash_params_start)
                if null_tag != 0x05 or null_start != null_end or null_end != field_end:
                    raise ValueError("invalid RSASSA-PSS hash parameters")
        elif tag == 0xA1:
            mgf_oid, mgf_params_start = _algorithm_identifier_parts(
                der, field_start, field_end
            )
            if mgf_oid != mgf1_oid or mgf_params_start >= field_end:
                raise ValueError("unsupported RSASSA-PSS mask generation algorithm")
            mgf_hash_oid, hash_params_start = _algorithm_identifier_parts(
                der, mgf_params_start, field_end
            )
            if hash_params_start < field_end:
                null_tag, null_start, null_end = _read_der_tlv(der, hash_params_start)
                if null_tag != 0x05 or null_start != null_end or null_end != field_end:
                    raise ValueError("invalid RSASSA-PSS MGF1 hash parameters")
        elif tag == 0xA2:
            integer_tag, integer_start, integer_end = _read_der_tlv(der, field_start)
            if integer_tag != 0x02 or integer_end != field_end:
                raise ValueError("invalid RSASSA-PSS saltLength")
            salt_length = _decode_der_nonnegative_integer(der, integer_start, integer_end)
            if salt_length == 20:
                raise ValueError("explicit DER default saltLength")
        elif tag == 0xA3:
            integer_tag, integer_start, integer_end = _read_der_tlv(der, field_start)
            if integer_tag != 0x02 or integer_end != field_end:
                raise ValueError("invalid RSASSA-PSS trailerField")
            trailer_field = _decode_der_nonnegative_integer(der, integer_start, integer_end)
            if trailer_field == 1:
                raise ValueError("explicit DER default trailerField")
            raise ValueError("unsupported RSASSA-PSS trailerField")
        offset = field_end
    return message_hash_oid, mgf_hash_oid


def _validate_crl_signature_algorithm_identifiers(der: bytes, label: str) -> None:
    """Require matching CRL signature identifiers and reject MD2/MD5/SHA-1."""
    try:
        tag, outer_content_start, outer_content_end = _read_der_tlv(der, 0)
        if tag != 0x30 or outer_content_end != len(der):
            raise ValueError("invalid CertificateList sequence")
        tbs_tag, tbs_content_start, tbs_content_end = _read_der_tlv(
            der, outer_content_start
        )
        if tbs_tag != 0x30 or tbs_content_end > outer_content_end:
            raise ValueError("missing TBSCertList sequence")
        first_tag, _, first_end = _read_der_tlv(der, tbs_content_start)
        inner_tlv_start = first_end if first_tag == 0x02 else tbs_content_start
        inner_tag, _, inner_tlv_end = _read_der_tlv(der, inner_tlv_start)
        if inner_tag != 0x30 or inner_tlv_end > tbs_content_end:
            raise ValueError("missing inner signature AlgorithmIdentifier")
        outer_alg_tag, _, outer_alg_end = _read_der_tlv(der, tbs_content_end)
        if outer_alg_tag != 0x30 or outer_alg_end > outer_content_end:
            raise ValueError("missing outer signature AlgorithmIdentifier")
        if der[inner_tlv_start:inner_tlv_end] != der[tbs_content_end:outer_alg_end]:
            raise RegistryHistoryError(f"{label}_crl_signature_algorithm_mismatch")

        algorithm_oid, params_start = _algorithm_identifier_parts(
            der, inner_tlv_start, inner_tlv_end
        )
        if algorithm_oid in _WEAK_CRL_SIGNATURE_OIDS:
            raise RegistryHistoryError(f"{label}_crl_signature_algorithm_weak")
        if algorithm_oid == _RSASSA_PSS_OID:
            hash_oids = _pss_hash_algorithm_oids(der, params_start, inner_tlv_end)
            if any(hash_oid in _WEAK_HASH_OIDS for hash_oid in hash_oids):
                raise RegistryHistoryError(f"{label}_crl_signature_algorithm_weak")
    except RegistryHistoryError:
        raise
    except (IndexError, TypeError, ValueError) as exc:
        raise RegistryHistoryError(f"{label}_crl_signature_algorithm_invalid") from exc


def _validate_crl_revoked_serial_numbers(der: bytes, label: str) -> None:
    """Reject revoked-certificate entries whose serial INTEGER is not positive DER."""
    try:
        outer_tag, outer_start, outer_end = _read_der_tlv(der, 0)
        if outer_tag != 0x30 or outer_end != len(der):
            raise ValueError("invalid CertificateList sequence")
        tbs_tag, tbs_start, tbs_end = _read_der_tlv(der, outer_start)
        if tbs_tag != 0x30 or tbs_end > outer_end:
            raise ValueError("invalid TBSCertList sequence")

        offset = tbs_start
        tag, _, field_end = _read_der_tlv(der, offset)
        if tag == 0x02:  # optional version
            offset = field_end

        # signature, issuer, and thisUpdate are mandatory and precede nextUpdate
        # and revokedCertificates in TBSCertList.
        for expected_tag in (0x30, 0x30, 0x17, 0x18):
            tag, _, field_end = _read_der_tlv(der, offset)
            if expected_tag == 0x17 and tag == 0x18:
                offset = field_end
                break
            if tag != expected_tag:
                if expected_tag == 0x17 and tag == 0x18:
                    offset = field_end
                    break
                raise ValueError("invalid TBSCertList field order")
            offset = field_end
            if expected_tag in (0x17, 0x18):
                break

        # nextUpdate is optional. If present, it is followed by the optional
        # revokedCertificates SEQUENCE.
        tag, _, field_end = _read_der_tlv(der, offset)
        if tag in (0x17, 0x18):
            offset = field_end
            tag, _, field_end = _read_der_tlv(der, offset)
        if tag != 0x30:
            return

        entries_end = field_end
        entry_offset = offset + (field_end - offset - (field_end - offset))
        # Re-read the SEQUENCE bounds to keep offsets explicit.
        _, entries_start, entries_end = _read_der_tlv(der, offset)
        entry_offset = entries_start
        while entry_offset < entries_end:
            entry_tag, entry_start, entry_end = _read_der_tlv(der, entry_offset)
            if entry_tag != 0x30:
                raise ValueError("invalid revoked-certificate entry")
            serial_tag, serial_start, serial_end = _read_der_tlv(der, entry_start)
            if serial_tag != 0x02:
                raise ValueError("missing revoked-certificate serial")
            serial = der[serial_start:serial_end]
            if (
                not serial
                or serial[0] & 0x80
                or (len(serial) > 1 and serial[0] == 0 and not serial[1] & 0x80)
                or not any(serial)
            ):
                raise RegistryHistoryError(f"{label}_crl_revoked_serial_invalid")

            date_tag, _, date_end = _read_der_tlv(der, serial_end)
            if date_tag not in (0x17, 0x18):
                raise ValueError("missing revoked-certificate revocationDate")
            if date_end < entry_end:
                extensions_tag, _, extensions_end = _read_der_tlv(der, date_end)
                if extensions_tag != 0x30 or extensions_end != entry_end:
                    raise ValueError("invalid revoked-certificate entry extensions")
            elif date_end != entry_end:
                raise ValueError("trailing revoked-certificate entry data")
            entry_offset = entry_end
        if entry_offset != entries_end:
            raise ValueError("misaligned revoked-certificate entries")
    except RegistryHistoryError:
        raise
    except (IndexError, TypeError, ValueError) as exc:
        raise RegistryHistoryError(f"{label}_crl_revoked_entry_invalid") from exc


def _validate_crl_required_extensions(text: str, label: str) -> tuple[str, int]:
    """Require RFC 5280 CRL Authority Key Identifier and CRL Number extensions."""
    lines = text.splitlines()
    version_headers = [
        line.strip() for line in lines if line.strip().startswith("Version ")
    ]
    if version_headers != ["Version 2 (0x1)"]:
        raise RegistryHistoryError(f"{label}_crl_version_invalid")
    if any(
        line.strip().startswith("X509v3 Delta CRL Indicator:") for line in lines
    ):
        raise RegistryHistoryError(f"{label}_delta_crl_unsupported")
    idp_headers = [
        index for index, line in enumerate(lines)
        if line.strip().startswith("X509v3 Issuing Distribution Point:")
    ]
    if len(idp_headers) > 1:
        raise RegistryHistoryError(f"{label}_crl_issuing_distribution_point_duplicated")
    if idp_headers:
        # IDP can restrict a CRL by distribution point, certificate type, or
        # revocation reason. This verifier supports only complete issuer-wide
        # CRLs, so reject the extension rather than risk partial coverage.
        raise RegistryHistoryError(f"{label}_crl_issuing_distribution_point_unsupported")
    # certificateIssuer is valid only in an indirect CRL whose IDP marks
    # indirectCRL=TRUE. This verifier supports direct issuer-wide CRLs only.
    # OpenSSL 3.5.5 accepts a malformed direct CRL carrying this extension and
    # can then ignore the revoked entry for the certificate being checked.
    if any(
        re.match(
            r"(?i)^\s*(?:X509v3 Certificate Issuer|2\.5\.29\.29)\s*:",
            line,
        )
        for line in lines
    ):
        raise RegistryHistoryError(f"{label}_crl_certificate_issuer_unsupported")
    if re.search(
        r"(?im)^[ \t]*X509v3 CRL Reason Code:[ \t]*(?:\r?\n[ \t]*)?Remove From CRL[ \t]*$",
        text,
    ):
        raise RegistryHistoryError(f"{label}_crl_remove_from_crl_in_complete_crl")
    aki_headers = [
        index for index, line in enumerate(lines)
        if line.strip().startswith("X509v3 Authority Key Identifier:")
    ]
    number_headers = [
        index for index, line in enumerate(lines)
        if line.strip().startswith("X509v3 CRL Number:")
    ]
    if len(aki_headers) != 1:
        raise RegistryHistoryError(f"{label}_crl_authority_key_identifier_missing_or_duplicated")
    if len(number_headers) != 1:
        raise RegistryHistoryError(f"{label}_crl_number_missing_or_duplicated")

    aki_header = lines[aki_headers[0]].strip()
    number_header = lines[number_headers[0]].strip()
    if aki_header.endswith(": critical") or number_header.endswith(": critical"):
        raise RegistryHistoryError(f"{label}_crl_required_extension_critical")

    aki_end = next(
        (
            index for index in range(aki_headers[0] + 1, len(lines))
            if lines[index].strip().startswith("X509v3 ")
        ),
        len(lines),
    )
    aki_body = lines[aki_headers[0] + 1:aki_end]
    # RFC 5280 requires authorityCertIssuer and authorityCertSerialNumber
    # to be present together when either optional field is included.
    aki_body_text = "\n".join(aki_body)
    issuer_present = re.search(
        r"(?im)^\s*(?:DirName|DNS|email|URI|IP Address|Registered ID|othername|X400Name|EdiPartyName)\s*:",
        aki_body_text,
    ) is not None
    serial_present = re.search(r"(?im)^\s*serial\s*:", aki_body_text) is not None
    if issuer_present != serial_present:
        raise RegistryHistoryError(
            f"{label}_crl_authority_key_identifier_invalid"
        )
    # OpenSSL renders CRL AKI keyIdentifier as colon-separated octets (without
    # the "keyid:" prefix used for certificate AKI in some text outputs).
    key_ids = [
        match.group(1)
        for line in aki_body
        if (
            match := re.fullmatch(
                r"\s*(?:keyid:)?([0-9A-Fa-f]{2}(?::[0-9A-Fa-f]{2})*)\s*",
                line,
                re.IGNORECASE,
            )
        )
    ]
    if len(key_ids) != 1:
        raise RegistryHistoryError(f"{label}_crl_authority_key_identifier_invalid")
    key_id = key_ids[0].replace(":", "")
    if not key_id or not re.fullmatch(r"[0-9A-Fa-f]+", key_id):
        raise RegistryHistoryError(f"{label}_crl_authority_key_identifier_invalid")

    number_values = [
        lines[index + 1].strip()
        for index in number_headers
        if index + 1 < len(lines)
    ]
    if len(number_values) != 1:
        raise RegistryHistoryError(f"{label}_crl_number_invalid")
    number_value = number_values[0]
    if re.fullmatch(r"(?:0|[1-9][0-9]*)", number_value):
        number = int(number_value)
    elif re.fullmatch(r"0[xX][0-9A-Fa-f]+", number_value):
        # OpenSSL switches to hexadecimal notation for sufficiently large
        # ASN.1 INTEGER values in its human-readable CRL output.
        number = int(number_value[2:], 16)
    else:
        raise RegistryHistoryError(f"{label}_crl_number_invalid")
    if number.bit_length() > 159:
        raise RegistryHistoryError(f"{label}_crl_number_invalid")
    return key_id.lower(), number


_TSA_TRUST_SNAPSHOT_TOKEN = object()


@dataclass(frozen=True, init=False)
class RFC3161TrustSnapshot:
    """Private, already pinned host TSA trust files shared by one archive audit."""

    trusted_ca_file: Path
    untrusted_chain_file: Path | None
    historical_tsa_crl_file: Path | None
    current_tsa_crl_file: Path | None
    trusted_ca_certificates: tuple[bytes, ...]
    untrusted_chain_certificates: tuple[bytes, ...]

    def __init__(
        self,
        trusted_ca_file: Path,
        untrusted_chain_file: Path | None = None,
        historical_tsa_crl_file: Path | None = None,
        current_tsa_crl_file: Path | None = None,
        *,
        trusted_ca_certificates: tuple[bytes, ...],
        untrusted_chain_certificates: tuple[bytes, ...],
        _token: object,
    ) -> None:
        if _token is not _TSA_TRUST_SNAPSHOT_TOKEN:
            raise RegistryHistoryError("timestamp_trust_snapshot_must_be_host_pinned")
        object.__setattr__(self, "trusted_ca_file", trusted_ca_file)
        object.__setattr__(self, "untrusted_chain_file", untrusted_chain_file)
        object.__setattr__(self, "historical_tsa_crl_file", historical_tsa_crl_file)
        object.__setattr__(self, "current_tsa_crl_file", current_tsa_crl_file)
        object.__setattr__(self, "trusted_ca_certificates", trusted_ca_certificates)
        object.__setattr__(self, "untrusted_chain_certificates", untrusted_chain_certificates)


def _make_rfc3161_trust_snapshot_from_pinned_paths(
    trusted_ca_file: Path,
    untrusted_chain_file: Path | None = None,
    historical_tsa_crl_file: Path | None = None,
    current_tsa_crl_file: Path | None = None,
) -> RFC3161TrustSnapshot:
    """Validate and wrap paths already pinned by the archive verifier."""
    trusted_ca_certificates = tuple(_enforce_pem_block_limit(
        _extract_pem_blocks(
            _read_bounded_file(
                trusted_ca_file, MAX_TSA_TRUST_FILE_BYTES,
                "timestamp_trust_bundle_unavailable",
            ),
            "CERTIFICATE", "timestamp_trust_bundle_invalid",
        ),
        MAX_TSA_CERTIFICATE_BLOCKS,
        "timestamp_trust_certificate_count_limit_exceeded",
    ))
    untrusted_chain_certificates: tuple[bytes, ...] = ()
    if untrusted_chain_file is not None:
        untrusted_chain_certificates = tuple(_enforce_pem_block_limit(
            _extract_pem_blocks(
                _read_bounded_file(
                    untrusted_chain_file, MAX_TSA_TRUST_FILE_BYTES,
                    "timestamp_untrusted_chain_unavailable",
                ),
                "CERTIFICATE", "timestamp_untrusted_chain_invalid",
            ),
            MAX_TSA_CERTIFICATE_BLOCKS,
            "rfc3161_certificate_count_limit_exceeded",
        ))
    return RFC3161TrustSnapshot(
        trusted_ca_file,
        untrusted_chain_file,
        historical_tsa_crl_file,
        current_tsa_crl_file,
        trusted_ca_certificates=trusted_ca_certificates,
        untrusted_chain_certificates=untrusted_chain_certificates,
        _token=_TSA_TRUST_SNAPSHOT_TOKEN,
    )


def _validate_event(event: Any) -> dict[str, Any]:
    if not isinstance(event, dict):
        raise RegistryHistoryError("history_event_must_be_object")
    required = {"event_id", "action", "key_id", "effective_at", "registry_sha256"}
    action = event.get("action")
    if not isinstance(action, str):
        raise RegistryHistoryError("invalid_history_action")
    action_fields = {
        "key_added": required,
        "key_retired": required,
        "key_revoked": required | {"reason"},
        "key_rotated": required | {"reason", "replacement_key_id"},
    }
    expected_fields = action_fields.get(action)
    if expected_fields is None:
        raise RegistryHistoryError("invalid_history_action")
    if set(event) != expected_fields:
        raise RegistryHistoryError("invalid_history_event_fields")
    for field in ("event_id", "key_id"):
        if not isinstance(event.get(field), str) or not event[field].strip():
            raise RegistryHistoryError(f"invalid_{field}")
    timestamp = event.get("effective_at")
    if not isinstance(timestamp, str) or not timestamp:
        raise RegistryHistoryError("invalid_effective_at")
    try:
        parsed = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
    except ValueError as exc:
        raise RegistryHistoryError("invalid_effective_at") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise RegistryHistoryError("effective_at_must_include_timezone")
    if not isinstance(event.get("registry_sha256"), str) or not _SHA256.fullmatch(
        event["registry_sha256"]
    ):
        raise RegistryHistoryError("invalid_registry_snapshot_sha256")
    if event["action"] in {"key_revoked", "key_rotated"}:
        reason = event.get("reason")
        if not isinstance(reason, str) or not reason.strip():
            raise RegistryHistoryError("history_event_reason_required")
    if event["action"] == "key_rotated":
        replacement = event.get("replacement_key_id")
        if not isinstance(replacement, str) or not replacement.strip():
            raise RegistryHistoryError("replacement_key_id_required")
        if replacement == event["key_id"]:
            raise RegistryHistoryError("replacement_key_id_must_differ")
    return event


def registry_snapshot_sha256(registry: dict[str, Any]) -> str:
    """Digest a registry snapshot using the shared canonical JSON encoding."""
    if not isinstance(registry, dict):
        raise RegistryHistoryError("registry_snapshot_must_be_object")
    return sha256_bytes(canonical_json_bytes(registry))



def verify_registry_history_snapshots(
    events: list[dict[str, Any]],
    registry_snapshots: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Verify each full registry snapshot and its exact lifecycle transition."""
    if not isinstance(events, list) or not isinstance(registry_snapshots, dict):
        raise RegistryHistoryError("history_snapshots_must_be_objects")

    referenced_digests = {
        event.get("registry_sha256")
        for event in events
        if isinstance(event, dict)
    }
    if set(registry_snapshots) != referenced_digests:
        raise RegistryHistoryError("history_snapshot_set_mismatch")

    previous_snapshot: dict[str, Any] | None = None
    previous_entries: dict[str, dict[str, Any]] | None = None
    verified = 0

    for index, event in enumerate(events):
        digest = event["registry_sha256"]
        snapshot = registry_snapshots.get(digest)
        if not isinstance(snapshot, dict) or registry_snapshot_sha256(snapshot) != digest:
            raise RegistryHistoryError("registry_history_snapshot_digest_mismatch")
        if snapshot.get("registry_version") != "1.0":
            raise RegistryHistoryError("unsupported_historical_registry_version")
        keys = snapshot.get("keys")
        if not isinstance(keys, list):
            raise RegistryHistoryError("historical_registry_keys_must_be_array")

        entries: dict[str, dict[str, Any]] = {}
        fingerprint_owners: dict[str, str] = {}
        for entry in keys:
            if not isinstance(entry, dict):
                raise RegistryHistoryError("historical_registry_entry_must_be_object")
            key_id = entry.get("key_id")
            if not isinstance(key_id, str) or not key_id.strip() or key_id in entries:
                raise RegistryHistoryError("historical_registry_key_id_missing_or_duplicated")
            if entry.get("status") not in {"active", "retired", "revoked"}:
                raise RegistryHistoryError("historical_registry_key_status_invalid")
            fingerprint = entry.get("public_key_sha256")
            if not isinstance(fingerprint, str) or not _SHA256.fullmatch(fingerprint):
                raise RegistryHistoryError("historical_registry_key_fingerprint_invalid")
            if fingerprint in fingerprint_owners:
                raise RegistryHistoryError(
                    "historical_registry_public_key_fingerprint_duplicated"
                )
            fingerprint_owners[fingerprint] = key_id
            entries[key_id] = entry

        key_id = event["key_id"]
        action = event["action"]
        current = entries.get(key_id)
        if current is None:
            raise RegistryHistoryError("history_event_key_missing_from_snapshot")

        if previous_snapshot is None:
            if index != 0 or action != "key_added":
                raise RegistryHistoryError("history_initial_snapshot_must_start_with_key_added")
            if set(entries) != {key_id}:
                raise RegistryHistoryError("history_initial_snapshot_contains_unregistered_keys")
            if current.get("status") != "active":
                raise RegistryHistoryError("history_key_added_snapshot_not_active")
        else:
            assert previous_entries is not None
            previous = previous_entries.get(key_id)
            if snapshot.get("registry_version") != previous_snapshot.get("registry_version"):
                raise RegistryHistoryError("history_snapshot_metadata_changed")
            current_metadata = {k: v for k, v in snapshot.items() if k != "keys"}
            previous_metadata = {k: v for k, v in previous_snapshot.items() if k != "keys"}
            if current_metadata != previous_metadata:
                raise RegistryHistoryError("history_snapshot_metadata_changed")

            if action == "key_added":
                if key_id in previous_entries:
                    raise RegistryHistoryError("history_key_added_but_key_already_existed")
                if set(entries) != set(previous_entries) | {key_id}:
                    raise RegistryHistoryError("history_snapshot_key_set_transition_mismatch")
                if current.get("status") != "active":
                    raise RegistryHistoryError("history_key_added_snapshot_not_active")
                if any(entries[existing_id] != old_entry for existing_id, old_entry in previous_entries.items()):
                    raise RegistryHistoryError("history_unrelated_key_entry_changed")

            elif action in {"key_retired", "key_revoked"}:
                if set(entries) != set(previous_entries):
                    raise RegistryHistoryError("history_snapshot_key_set_transition_mismatch")
                if previous is None:
                    code = "history_key_retirement_without_active_snapshot" if action == "key_retired" else "history_key_revocation_without_live_snapshot"
                    raise RegistryHistoryError(code)
                expected = dict(previous)
                if action == "key_retired":
                    if previous.get("status") != "active":
                        raise RegistryHistoryError("history_key_retirement_without_active_snapshot")
                    if current.get("status") != "retired":
                        raise RegistryHistoryError("history_key_retirement_snapshot_not_retired")
                    if current.get("retired_at") != event["effective_at"]:
                        raise RegistryHistoryError("history_key_retirement_snapshot_time_mismatch")
                    if current.get("public_key_sha256") != previous.get("public_key_sha256"):
                        raise RegistryHistoryError("history_key_fingerprint_changed")
                    expected.update({"status": "retired", "retired_at": event["effective_at"]})
                else:
                    if previous.get("status") not in {"active", "retired"}:
                        raise RegistryHistoryError("history_key_revocation_without_live_snapshot")
                    if current.get("status") != "revoked":
                        raise RegistryHistoryError("history_key_revocation_snapshot_not_revoked")
                    if current.get("revoked_at") != event["effective_at"]:
                        raise RegistryHistoryError("history_key_revocation_snapshot_time_mismatch")
                    if current.get("public_key_sha256") != previous.get("public_key_sha256"):
                        raise RegistryHistoryError("history_key_fingerprint_changed")
                    expected.update({
                        "status": "revoked",
                        "revoked_at": event["effective_at"],
                        "revocation_reason": event["reason"],
                    })
                if current != expected:
                    raise RegistryHistoryError("history_key_lifecycle_transition_mismatch")
                if any(
                    entries[existing_id] != old_entry
                    for existing_id, old_entry in previous_entries.items()
                    if existing_id != key_id
                ):
                    raise RegistryHistoryError("history_unrelated_key_entry_changed")

            elif action == "key_rotated":
                replacement_id = event["replacement_key_id"]
                replacement = entries.get(replacement_id)
                if previous is None or previous.get("status") != "active":
                    raise RegistryHistoryError("history_key_rotation_without_active_snapshot")
                if replacement_id in previous_entries:
                    raise RegistryHistoryError("history_key_rotation_replacement_already_existed")
                if set(entries) != set(previous_entries) | {replacement_id}:
                    raise RegistryHistoryError("history_snapshot_key_set_transition_mismatch")
                expected_old = dict(previous)
                expected_old.update({
                    "status": "retired",
                    "retired_at": event["effective_at"],
                })
                if current.get("status") != "retired":
                    raise RegistryHistoryError("history_key_rotation_old_key_not_retired")
                if current.get("retired_at") != event["effective_at"]:
                    raise RegistryHistoryError("history_key_rotation_retirement_time_mismatch")
                if current.get("public_key_sha256") != previous.get("public_key_sha256"):
                    raise RegistryHistoryError("history_key_fingerprint_changed")
                if current != expected_old:
                    raise RegistryHistoryError("history_key_rotation_old_key_transition_mismatch")
                if replacement is None or replacement.get("status") != "active":
                    raise RegistryHistoryError("history_key_rotation_replacement_not_active")
                replacement_fingerprint = replacement.get("public_key_sha256")
                if not isinstance(replacement_fingerprint, str) or not _SHA256.fullmatch(
                    replacement_fingerprint
                ):
                    raise RegistryHistoryError(
                        "history_key_rotation_replacement_fingerprint_invalid"
                    )
                if replacement_fingerprint == current.get("public_key_sha256"):
                    raise RegistryHistoryError(
                        "history_key_rotation_replacement_key_not_new"
                    )
                if any(
                    entries[existing_id] != old_entry
                    for existing_id, old_entry in previous_entries.items()
                    if existing_id != key_id
                ):
                    raise RegistryHistoryError("history_unrelated_key_entry_changed")

            else:
                raise RegistryHistoryError("unsupported_history_snapshot_action")

        previous_snapshot = snapshot
        previous_entries = entries
        verified += 1

    return {"status": "verified", "snapshot_count": verified}

def build_history_record(
    event: dict[str, Any],
    sequence: int,
    previous_event_sha256: str | None = None,
) -> dict[str, Any]:
    """Build one deterministic record; storage/append-only enforcement is host-owned."""
    _validate_event(event)
    if not isinstance(sequence, int) or isinstance(sequence, bool) or sequence < 1:
        raise RegistryHistoryError("invalid_history_sequence")
    previous = previous_event_sha256 or GENESIS_HASH
    if not isinstance(previous, str) or not _SHA256.fullmatch(previous):
        raise RegistryHistoryError("invalid_previous_event_sha256")
    if sequence == 1 and previous != GENESIS_HASH:
        raise RegistryHistoryError("first_event_must_use_genesis_hash")
    body = {
        "sequence": sequence,
        "previous_event_sha256": previous,
        "event": event,
    }
    return {**body, "event_sha256": sha256_bytes(canonical_json_bytes(body))}


def build_history_checkpoint(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Return a checkpoint digest for storage outside the editable history log."""
    if not isinstance(records, list):
        raise RegistryHistoryError("history_records_must_be_array")
    if records:
        last = records[-1]
        if not isinstance(last, dict) or not isinstance(last.get("event_sha256"), str):
            raise RegistryHistoryError("invalid_history_head_record")
        head = last["event_sha256"]
    else:
        head = GENESIS_HASH
    return {"event_count": len(records), "head_sha256": head}



def build_history_anchor_statement(
    log_id: str,
    checkpoint: dict[str, Any],
    anchored_at: str,
    anchor_key_id: str,
) -> dict[str, Any]:
    """Build the exact statement an independent anchor signer must sign."""
    if not isinstance(log_id, str) or not log_id.strip():
        raise RegistryHistoryError("history_anchor_log_id_required")
    if not isinstance(anchor_key_id, str) or not anchor_key_id.strip():
        raise RegistryHistoryError("history_anchor_key_id_required")
    if not isinstance(checkpoint, dict) or set(checkpoint) != {"event_count", "head_sha256"}:
        raise RegistryHistoryError("invalid_history_anchor_checkpoint")
    count = checkpoint.get("event_count")
    head = checkpoint.get("head_sha256")
    if not isinstance(count, int) or isinstance(count, bool) or count < 0:
        raise RegistryHistoryError("invalid_history_anchor_event_count")
    if not isinstance(head, str) or not _SHA256.fullmatch(head):
        raise RegistryHistoryError("invalid_history_anchor_head_sha256")
    if not isinstance(anchored_at, str) or not anchored_at.strip():
        raise RegistryHistoryError("history_anchor_timestamp_required")
    try:
        parsed = datetime.fromisoformat(anchored_at.replace("Z", "+00:00"))
    except ValueError as exc:
        raise RegistryHistoryError("invalid_history_anchor_timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise RegistryHistoryError("history_anchor_timestamp_must_include_timezone")
    return {
        "anchor_version": "1.0",
        "log_id": log_id,
        "anchor_key_id": anchor_key_id,
        "anchored_at": anchored_at,
        "checkpoint": {"event_count": count, "head_sha256": head},
    }



def _snapshot_trust_input(
    source: Path,
    destination: Path,
    error_code: str,
) -> Path:
    """Copy one host trust input from pinned bytes into a private work directory."""
    if not isinstance(source, Path):
        raise RegistryHistoryError(error_code)
    try:
        content = read_regular_file(
            source.parent, source.name, max_bytes=16 * 1024 * 1024
        )
    except (OSError, SafeFileError) as exc:
        raise RegistryHistoryError(error_code) from exc
    destination.write_bytes(content)
    return destination


def verify_rfc3161_timestamp(
    data: bytes,
    timestamp_response: Path,
    trusted_ca_file: Path,
    untrusted_chain_file: Path | None = None,
    historical_tsa_crl_file: Path | None = None,
    current_tsa_crl_file: Path | None = None,
    require_tsa_revocation: bool = False,
    now: datetime | None = None,
    trust_snapshot: RFC3161TrustSnapshot | None = None,
) -> dict[str, str]:
    """Verify an RFC 3161 token and optionally check historical and current TSA revocation.

    CRLs are independent host inputs. The historical CRL must cover genTime.
    The current CRL must be fresh at audit time. Current revocation is deliberately
    conservative: a currently revoked TSA certificate is rejected even when its
    revocation date is later than the timestamp.
    """
    if not isinstance(data, bytes) or not data:
        raise RegistryHistoryError("timestamped_data_must_be_nonempty_bytes")
    if trust_snapshot is not None and (
        not isinstance(trust_snapshot, RFC3161TrustSnapshot)
        or trust_snapshot.trusted_ca_file != trusted_ca_file
        or trust_snapshot.untrusted_chain_file != untrusted_chain_file
        or trust_snapshot.historical_tsa_crl_file != historical_tsa_crl_file
        or trust_snapshot.current_tsa_crl_file != current_tsa_crl_file
    ):
        raise RegistryHistoryError("timestamp_trust_snapshot_mismatch")
    if not isinstance(require_tsa_revocation, bool):
        raise RegistryHistoryError("invalid_require_tsa_revocation_policy")
    crl_paths_supplied = (
        historical_tsa_crl_file is not None or current_tsa_crl_file is not None
    )
    if crl_paths_supplied and (
        historical_tsa_crl_file is None or current_tsa_crl_file is None
    ):
        raise RegistryHistoryError("historical_and_current_tsa_crls_must_be_supplied_together")
    if require_tsa_revocation and not crl_paths_supplied:
        raise RegistryHistoryError("tsa_revocation_crls_required")

    for path, error_code in (
        (timestamp_response, "timestamp_response_unavailable"),
        (trusted_ca_file, "timestamp_trust_bundle_unavailable"),
    ):
        if not isinstance(path, Path) or path.is_symlink() or not path.is_file():
            raise RegistryHistoryError(error_code)
    if untrusted_chain_file is not None and (
        not isinstance(untrusted_chain_file, Path)
        or untrusted_chain_file.is_symlink()
        or not untrusted_chain_file.is_file()
    ):
        raise RegistryHistoryError("timestamp_untrusted_chain_unavailable")
    for crl_path, error_code in (
        (historical_tsa_crl_file, "historical_tsa_crl_unavailable"),
        (current_tsa_crl_file, "current_tsa_crl_unavailable"),
    ):
        if crl_path is not None and (
            not isinstance(crl_path, Path)
            or crl_path.is_symlink()
            or not crl_path.is_file()
        ):
            raise RegistryHistoryError(error_code)

    audit_time = now or datetime.now(timezone.utc)
    if audit_time.tzinfo is None or audit_time.utcoffset() is None:
        raise RegistryHistoryError("verification_time_must_include_timezone")
    audit_time = audit_time.astimezone(timezone.utc)

    with tempfile.TemporaryDirectory(prefix="rfc3161-verify-") as temp_dir:
        work = Path(temp_dir)
        # Read each host-supplied trust input once through a pinned descriptor.
        # OpenSSL and all subsequent parsing use only these private snapshots.
        timestamp_response = _snapshot_trust_input(
            timestamp_response, work / "timestamp-response.tsr",
            "timestamp_response_unavailable",
        )
        if trust_snapshot is None:
            trusted_ca_file = _snapshot_trust_input(
                trusted_ca_file, work / "trusted-ca.pem",
                "timestamp_trust_bundle_unavailable",
            )
            if untrusted_chain_file is not None:
                untrusted_chain_file = _snapshot_trust_input(
                    untrusted_chain_file, work / "untrusted-chain-input.pem",
                    "timestamp_untrusted_chain_unavailable",
                )
            if historical_tsa_crl_file is not None:
                historical_tsa_crl_file = _snapshot_trust_input(
                    historical_tsa_crl_file, work / "historical-input.crl",
                    "historical_tsa_crl_unavailable",
                )
            if current_tsa_crl_file is not None:
                current_tsa_crl_file = _snapshot_trust_input(
                    current_tsa_crl_file, work / "current-input.crl",
                    "current_tsa_crl_unavailable",
                )
        assert timestamp_response is not None and trusted_ca_file is not None
        # Validate complete certificate bundles before OpenSSL consumes them.
        # OpenSSL may accept the first valid PEM certificate and ignore a
        # malformed trailing block, which would otherwise hide bad input.
        root_blocks: list[bytes] = (
            list(trust_snapshot.trusted_ca_certificates)
            if trust_snapshot is not None else []
        )
        external_chain_blocks: list[bytes] = (
            list(trust_snapshot.untrusted_chain_certificates)
            if trust_snapshot is not None else []
        )
        if trust_snapshot is None:
            root_blocks = _enforce_pem_block_limit(
                _extract_pem_blocks(
                    _read_bounded_file(
                        trusted_ca_file, MAX_TSA_TRUST_FILE_BYTES,
                        "timestamp_trust_bundle_unavailable",
                    ),
                    "CERTIFICATE", "timestamp_trust_bundle_invalid",
                ),
                MAX_TSA_CERTIFICATE_BLOCKS,
                "timestamp_trust_certificate_count_limit_exceeded",
            )
            if untrusted_chain_file is not None:
                external_chain_blocks = _enforce_pem_block_limit(
                    _extract_pem_blocks(
                        _read_bounded_file(
                            untrusted_chain_file, MAX_TSA_TRUST_FILE_BYTES,
                            "timestamp_untrusted_chain_unavailable",
                        ),
                        "CERTIFICATE", "timestamp_untrusted_chain_invalid",
                    ),
                    MAX_TSA_CERTIFICATE_BLOCKS,
                    "rfc3161_certificate_count_limit_exceeded",
                )
        data_path = work / "timestamped-data.bin"
        data_path.write_bytes(data)
        try:
            details = _run_bounded_process(
                ["openssl", "ts", "-reply", "-in", str(timestamp_response), "-text"],
                check=False, capture_output=True, text=True, timeout=20,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise RegistryHistoryError("rfc3161_response_parser_unavailable") from exc
        if details.returncode != 0:
            raise RegistryHistoryError("rfc3161_response_parse_failed")

        generation_time: datetime | None = None
        for line in details.stdout.splitlines():
            stripped = line.strip()
            if stripped.lower().startswith("time stamp:"):
                value = stripped.split(":", 1)[1].strip()
                try:
                    generation_time = parsedate_to_datetime(value)
                except (TypeError, ValueError, OverflowError) as exc:
                    raise RegistryHistoryError("rfc3161_generation_time_invalid") from exc
                break
        if generation_time is None or generation_time.tzinfo is None:
            raise RegistryHistoryError("rfc3161_generation_time_missing")
        generation_time = generation_time.astimezone(timezone.utc)
        if generation_time > audit_time:
            raise RegistryHistoryError("rfc3161_generation_time_in_future")
        # This candidate time is not trusted until OpenSSL verifies the token
        # signature and exact message imprint below.
        attime = str(int(generation_time.timestamp()))
        command = [
            "openssl", "ts", "-verify", "-in", str(timestamp_response),
            "-data", str(data_path), "-CAfile", str(trusted_ca_file),
            "-purpose", "timestampsign", "-policy_check", "-attime", attime,
        ]
        if untrusted_chain_file is not None:
            command.extend(["-untrusted", str(untrusted_chain_file)])
        try:
            verified = _run_bounded_process(
                command, check=False, capture_output=True, text=True, timeout=20,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise RegistryHistoryError("rfc3161_verifier_unavailable") from exc
        if verified.returncode != 0:
            raise RegistryHistoryError("rfc3161_signature_or_trust_verification_failed")

        revocation_status = "not_checked"
        if historical_tsa_crl_file is not None and current_tsa_crl_file is not None:
            token_path = work / "timestamp-token.der"
            signer_path = work / "tsa-signer.pem"
            token_certs_path = work / "token-certificates.pem"
            cms_content_path = work / "timestamp-content.der"
            try:
                extracted = _run_bounded_process(
                    ["openssl", "ts", "-reply", "-in", str(timestamp_response),
                     "-token_out", "-out", str(token_path)],
                    check=False, capture_output=True, text=True, timeout=20,
                )
                if extracted.returncode != 0:
                    raise RegistryHistoryError("rfc3161_token_extraction_failed")
                signer = _run_bounded_process(
                    ["openssl", "cms", "-verify", "-inform", "DER", "-in",
                     str(token_path), "-noverify", "-signer", str(signer_path),
                     "-out", str(cms_content_path)],
                    check=False, capture_output=True, text=True, timeout=20,
                )
                if signer.returncode != 0 or not signer_path.is_file():
                    raise RegistryHistoryError("rfc3161_signer_certificate_extraction_failed")
                certs = _run_bounded_process(
                    ["openssl", "pkcs7", "-inform", "DER", "-in", str(token_path),
                     "-print_certs", "-out", str(token_certs_path)],
                    check=False, capture_output=True, text=True, timeout=20,
                )
                if certs.returncode != 0:
                    raise RegistryHistoryError("rfc3161_certificate_chain_extraction_failed")
            except (OSError, subprocess.TimeoutExpired) as exc:
                raise RegistryHistoryError("rfc3161_revocation_tools_unavailable") from exc

            pem_blocks = _enforce_pem_block_limit(
                _extract_pem_blocks(
                    _read_bounded_file(
                        token_certs_path, MAX_TSA_TRUST_FILE_BYTES,
                        "rfc3161_certificate_chain_output_too_large_or_unsafe",
                    ),
                    "CERTIFICATE", "rfc3161_embedded_signer_chain_invalid",
                ),
                MAX_TSA_CERTIFICATE_BLOCKS,
                "rfc3161_certificate_count_limit_exceeded",
            )
            if not pem_blocks:
                raise RegistryHistoryError("rfc3161_embedded_signer_chain_missing")
            chain_path = work / "untrusted-chain.pem"
            chain_bytes = b"\n".join(pem_blocks) + b"\n"
            if untrusted_chain_file is not None:
                external_chain_bytes = _read_bounded_file(
                    untrusted_chain_file, MAX_TSA_TRUST_FILE_BYTES,
                    "timestamp_untrusted_chain_unavailable",
                )
                chain_bytes += external_chain_bytes
            chain_path.write_bytes(chain_bytes)

            # Treat CRL inputs as PEM bundles. Validate every non-root
            # certificate supplied for the TSA path independently. This avoids
            # -crl_check_all, which would also require a CRL for the trust anchor.
            certificate_blocks = _enforce_pem_block_limit(
                _extract_pem_blocks(
                    _read_bounded_file(
                        chain_path, MAX_TSA_CHAIN_BYTES,
                        "rfc3161_certificate_chain_output_too_large_or_unsafe",
                    ),
                    "CERTIFICATE", "rfc3161_certificate_chain_invalid",
                ),
                MAX_TSA_CERTIFICATE_BLOCKS,
                "rfc3161_certificate_count_limit_exceeded",
            )
            def certificate_fingerprint(block: bytes, label: str) -> str:
                cert_file = work / f"{label}.pem"
                cert_file.write_bytes(block + b"\n")
                try:
                    result = _run_bounded_process(
                        ["openssl", "x509", "-in", str(cert_file), "-noout", "-fingerprint", "-sha256"],
                        check=False, capture_output=True, text=True, timeout=20,
                    )
                except (OSError, subprocess.TimeoutExpired) as exc:
                    raise RegistryHistoryError("tsa_certificate_inspection_unavailable") from exc
                if result.returncode != 0 or "=" not in result.stdout:
                    raise RegistryHistoryError("tsa_certificate_inspection_failed")
                return result.stdout.strip().split("=", 1)[1].replace(":", "").lower()

            trusted_fingerprints = {
                certificate_fingerprint(block, f"trusted-root-{index}")
                for index, block in enumerate(root_blocks)
            }
            signer_blocks = _enforce_pem_block_limit(
                _extract_pem_blocks(
                    _read_bounded_file(
                        signer_path, MAX_TSA_TRUST_FILE_BYTES,
                        "rfc3161_signer_certificate_output_too_large_or_unsafe",
                    ),
                    "CERTIFICATE", "rfc3161_signer_certificate_invalid",
                ),
                1,
                "rfc3161_signer_certificate_invalid",
            )
            if len(signer_blocks) != 1:
                raise RegistryHistoryError("rfc3161_signer_certificate_invalid")
            # OpenSSL's human-readable chain output identifies path nodes by
            # depth and distinguished name, not by certificate fingerprint.
            # Resolve each non-root node against the actual child's AKI and the
            # candidate issuer's SKI. Subject/issuer names alone are not unique.
            try:
                resolved_chain = _run_bounded_process(
                    [
                        "openssl", "verify", "-show_chain", "-nameopt", "RFC2253",
                        "-CAfile", str(trusted_ca_file), "-untrusted", str(chain_path),
                        "-purpose", "timestampsign", "-policy_check", "-attime", attime, str(signer_path),
                    ],
                    check=False, capture_output=True, text=True, timeout=20,
                )
            except (OSError, subprocess.TimeoutExpired) as exc:
                raise RegistryHistoryError("rfc3161_chain_resolution_unavailable") from exc
            if resolved_chain.returncode != 0:
                raise RegistryHistoryError("rfc3161_signer_chain_resolution_failed")

            chain_subjects: list[str] = []
            for line in resolved_chain.stdout.splitlines():
                match = re.match(
                    r"^\s*depth=(\d+):\s*(.*?)(?:\s+\((?:untrusted|trusted)\))?\s*$",
                    line,
                )
                if match:
                    depth = int(match.group(1))
                    if depth != len(chain_subjects):
                        raise RegistryHistoryError("rfc3161_signer_chain_resolution_failed")
                    chain_subjects.append(match.group(2).strip())
            if len(chain_subjects) < 2:
                raise RegistryHistoryError("rfc3161_signer_chain_resolution_failed")

            def certificate_identity(
                block: bytes,
                label: str,
                *,
                check_crl_distribution_points: bool = True,
            ) -> tuple[str, str, str | None, str | None]:
                cert_file = work / f"{label}-identity.pem"
                cert_file.write_bytes(block + b"\n")
                try:
                    result = _run_bounded_process(
                        [
                            "openssl", "x509", "-in", str(cert_file), "-noout",
                            "-subject", "-issuer",
                            "-ext", "subjectKeyIdentifier,authorityKeyIdentifier,crlDistributionPoints",
                            "-nameopt", "RFC2253",
                        ],
                        check=False, capture_output=True, text=True, timeout=20,
                    )
                except (OSError, subprocess.TimeoutExpired) as exc:
                    raise RegistryHistoryError("tsa_certificate_inspection_unavailable") from exc
                lines = [line.strip() for line in result.stdout.splitlines() if line.strip()]
                if (
                    result.returncode != 0 or len(lines) < 2
                    or not lines[0].startswith("subject=")
                    or not lines[1].startswith("issuer=")
                ):
                    raise RegistryHistoryError("tsa_certificate_inspection_failed")
                # OpenSSL 3.5.5 path building compares present AKI fields
                # independently and does not enforce RFC 5280's required
                # authorityCertIssuer / authorityCertSerialNumber pairing.
                # Inspect the decoded extension before using its keyIdentifier
                # for the application's issuer-candidate resolution.
                aki_extension = re.search(
                    r"(?m)^X509v3 Authority Key Identifier:[ \t]*\r?\n"
                    r"((?:^[ \t]+.*(?:\r?\n|$))*)",
                    result.stdout,
                )
                if aki_extension is not None:
                    aki_text = aki_extension.group(1)
                    issuer_present = re.search(
                        r"(?im)^\s*(?:DirName|DNS|email|URI|IP Address|Registered ID|othername|X400Name|EdiPartyName)\s*:",
                        aki_text,
                    ) is not None
                    serial_present = re.search(
                        r"(?im)^\s*serial\s*:", aki_text
                    ) is not None
                    if issuer_present != serial_present:
                        raise RegistryHistoryError(
                            "tsa_certificate_aki_issuer_serial_unpaired"
                        )
                # This verifier supports direct, issuer-wide CRLs only. A
                # certificate DP with cRLIssuer requires a matching delegated
                # CRL issuer and an indirectCRL IDP; OpenSSL's -crl_check does
                # not enforce that certificate-side relationship.
                if check_crl_distribution_points and re.search(
                    r"(?im)^\s*CRL Issuer:\s*$", result.stdout
                ):
                    raise RegistryHistoryError(
                        "rfc3161_delegated_crl_distribution_point_unsupported"
                    )

                def key_identifier(extension_name: str) -> str | None:
                    extension = re.search(
                        rf"X509v3 {extension_name}:\s*\n\s*([^\n]+)",
                        result.stdout,
                    )
                    if extension is None:
                        return None
                    key_id = re.search(
                        r"(?i)(?:keyid:)?([0-9a-f]{2}(?::[0-9a-f]{2})*)",
                        extension.group(1),
                    )
                    return key_id.group(1).replace(":", "").lower() if key_id else None

                return (
                    lines[0].split("=", 1)[1],
                    lines[1].split("=", 1)[1],
                    key_identifier("Subject Key Identifier"),
                    key_identifier("Authority Key Identifier"),
                )

            trusted_identities = [
                certificate_identity(
                    block,
                    f"trusted-root-{index}",
                    check_crl_distribution_points=False,
                )
                for index, block in enumerate(root_blocks)
            ]
            candidate_identities = [
                (block, certificate_identity(block, f"tsa-chain-cert-{index}"))
                for index, block in enumerate(certificate_blocks)
            ]
            signer_identity = certificate_identity(signer_blocks[0], "tsa-signer")
            candidate_certificates: dict[str, bytes] = {
                certificate_fingerprint(signer_blocks[0], "tsa-signer-fingerprint"): signer_blocks[0]
            }
            # The external chain file is an explicit host-supplied set of
            # additional chain candidates. Preserve the existing conservative
            # contract: every non-root certificate in that bundle is checked
            # for revocation, including cross-signed alternatives.
            for index, block in enumerate(external_chain_blocks):
                fingerprint = certificate_fingerprint(
                    block, f"tsa-external-chain-cert-{index}"
                )
                if fingerprint not in trusted_fingerprints:
                    candidate_certificates[fingerprint] = block
            child_authority_key_id = signer_identity[3]

            # Depth zero is the exact signer extracted from CMS SignerInfo. Do
            # not admit another CMS certificate with matching names as a
            # substitute. Each following node must match both the OpenSSL path
            # names and the child's AKI -> issuer SKI link.
            for depth in range(1, len(chain_subjects)):
                expected_subject = chain_subjects[depth]
                expected_issuer = (
                    chain_subjects[depth + 1]
                    if depth + 1 < len(chain_subjects) else None
                )

                def matches_path_node(identity: tuple[str, str, str | None, str | None]) -> bool:
                    subject, issuer, subject_key_id, _ = identity
                    if subject != expected_subject or issuer != expected_issuer:
                        return False
                    if child_authority_key_id is not None:
                        return subject_key_id == child_authority_key_id
                    return True

                if depth == len(chain_subjects) - 1:
                    trusted_matches = [
                        identity for identity in trusted_identities
                        if identity[0] == expected_subject
                        and (
                            child_authority_key_id is None
                            or identity[2] == child_authority_key_id
                        )
                    ]
                    if len(trusted_matches) == 1:
                        break
                    raise RegistryHistoryError("rfc3161_signer_chain_resolution_failed")

                path_matches: dict[str, tuple[bytes, tuple[str, str, str | None, str | None]]] = {}
                for block, identity in candidate_identities:
                    if matches_path_node(identity):
                        fingerprint = certificate_fingerprint(
                            block, f"tsa-path-match-{depth}-{len(path_matches)}"
                        )
                        path_matches[fingerprint] = (block, identity)
                if len(path_matches) != 1:
                    raise RegistryHistoryError("rfc3161_signer_chain_resolution_failed")
                selected_block, selected_identity = next(iter(path_matches.values()))
                fingerprint = certificate_fingerprint(
                    selected_block, f"tsa-selected-chain-cert-{depth}"
                )
                if fingerprint not in trusted_fingerprints:
                    candidate_certificates[fingerprint] = selected_block
                child_authority_key_id = selected_identity[3]

            if not candidate_certificates:
                raise RegistryHistoryError("rfc3161_non_root_chain_missing")

            def crl_bundle_dates(
                path: Path, label: str
            ) -> list[tuple[str, str, int, datetime, datetime]]:
                blocks = _enforce_pem_block_limit(
                    _extract_pem_blocks(
                        _read_bounded_file(
                            path, MAX_TSA_TRUST_FILE_BYTES,
                            f"{label}_crl_too_large_or_unsafe",
                        ),
                        "X509 CRL", f"{label}_crl_invalid",
                    ),
                    MAX_TSA_CRL_BLOCKS,
                    f"{label}_crl_count_limit_exceeded",
                )
                if not blocks:
                    raise RegistryHistoryError(f"{label}_crl_invalid")
                dates: list[tuple[str, str, int, datetime, datetime]] = []
                seen_issuers: set[tuple[str, str]] = set()
                for index, block in enumerate(blocks):
                    crl_path = work / f"{label}-{index}.crl"
                    try:
                        crl_der = base64.b64decode(
                            b"".join(block.splitlines()[1:-1]), validate=True
                        )
                    except (binascii.Error, ValueError) as exc:
                        raise RegistryHistoryError(f"{label}_crl_invalid") from exc
                    _validate_crl_signature_algorithm_identifiers(crl_der, label)
                    _validate_crl_revoked_serial_numbers(crl_der, label)
                    crl_path.write_bytes(block + b"\n")
                    try:
                        parsed_crl = _run_bounded_process(
                            ["openssl", "crl", "-in", str(crl_path), "-noout", "-lastupdate", "-nextupdate"],
                            check=False, capture_output=True, text=True, timeout=20,
                        )
                    except (OSError, subprocess.TimeoutExpired) as exc:
                        raise RegistryHistoryError(f"{label}_crl_parser_unavailable") from exc
                    if parsed_crl.returncode != 0:
                        raise RegistryHistoryError(f"{label}_crl_invalid")
                    try:
                        extensions_result = _run_bounded_process(
                            ["openssl", "crl", "-in", str(crl_path), "-noout", "-text"],
                            check=False, capture_output=True, text=True, timeout=20,
                        )
                    except (OSError, subprocess.TimeoutExpired) as exc:
                        raise RegistryHistoryError(
                            f"{label}_crl_extension_inspection_unavailable"
                        ) from exc
                    if extensions_result.returncode != 0:
                        raise RegistryHistoryError(f"{label}_crl_extension_inspection_failed")
                    aki_key_id, crl_number = _validate_crl_required_extensions(
                        extensions_result.stdout, label
                    )
                    try:
                        issuer_result = _run_bounded_process(
                            ["openssl", "crl", "-in", str(crl_path), "-noout",
                             "-issuer", "-nameopt", "RFC2253"],
                            check=False, capture_output=True, text=True, timeout=20,
                        )
                    except (OSError, subprocess.TimeoutExpired) as exc:
                        raise RegistryHistoryError(
                            f"{label}_crl_issuer_inspection_unavailable"
                        ) from exc
                    if issuer_result.returncode != 0:
                        raise RegistryHistoryError(f"{label}_crl_issuer_invalid")
                    issuer_lines = [
                        line.strip() for line in issuer_result.stdout.splitlines()
                        if line.strip()
                    ]
                    if len(issuer_lines) != 1 or not issuer_lines[0].startswith("issuer="):
                        raise RegistryHistoryError(f"{label}_crl_issuer_invalid")
                    # OpenSSL compares X.509 names case-insensitively and
                    # normalizes insignificant whitespace. Apply the same
                    # conservative textual normalization before duplicate checks.
                    issuer = " ".join(issuer_lines[0].casefold().split())
                    # Issuer DN alone is not a unique CRL signer identity.
                    # RFC 5280 AKI distinguishes concurrent or rollover CA keys
                    # that use the same subject name.
                    issuer_key = (issuer, aki_key_id)
                    if issuer_key in seen_issuers:
                        raise RegistryHistoryError(f"{label}_duplicate_crl_issuer")
                    seen_issuers.add(issuer_key)
                    values: dict[str, datetime] = {}
                    for line in parsed_crl.stdout.splitlines():
                        if "=" not in line:
                            continue
                        field, value = line.split("=", 1)
                        if field in {"lastUpdate", "nextUpdate"}:
                            if value.strip().upper() == "NONE":
                                # OpenSSL renders an omitted optional nextUpdate as NONE.
                                # Treat it as absent so the required-window check reports
                                # the precise reason instead of a generic date parse error.
                                continue
                            try:
                                parsed_date = parsedate_to_datetime(value.strip())
                            except (TypeError, ValueError, OverflowError) as exc:
                                raise RegistryHistoryError(f"{label}_crl_dates_invalid") from exc
                            if parsed_date.tzinfo is None:
                                raise RegistryHistoryError(f"{label}_crl_dates_invalid")
                            values[field] = parsed_date.astimezone(timezone.utc)
                    if set(values) != {"lastUpdate", "nextUpdate"}:
                        raise RegistryHistoryError(f"{label}_crl_validity_window_missing")
                    dates.append((
                        issuer, aki_key_id, crl_number,
                        values["lastUpdate"], values["nextUpdate"],
                    ))
                return dates

            historical_dates = crl_bundle_dates(historical_tsa_crl_file, "historical_tsa")
            if any(
                not start_time <= generation_time < end_time
                for _, _, _, start_time, end_time in historical_dates
            ):
                raise RegistryHistoryError("historical_tsa_crl_stale_or_not_yet_valid")
            current_dates = crl_bundle_dates(current_tsa_crl_file, "current_tsa")
            if any(
                not start_time <= audit_time < end_time
                for _, _, _, start_time, end_time in current_dates
            ):
                raise RegistryHistoryError("current_tsa_crl_stale_or_not_yet_valid")

            historical_by_issuer_key = {
                (issuer, aki): (number, last_update)
                for issuer, aki, number, last_update, _ in historical_dates
            }
            for issuer, aki, number, last_update, _ in current_dates:
                previous = historical_by_issuer_key.get((issuer, aki))
                if previous is None:
                    continue
                previous_number, previous_update = previous
                if (
                    number < previous_number
                    or last_update < previous_update
                    or (number == previous_number and last_update != previous_update)
                ):
                    raise RegistryHistoryError("current_tsa_crl_number_rollback")

            for index, certificate in enumerate(candidate_certificates.values()):
                target_path = work / f"tsa-chain-target-{index}.pem"
                target_path.write_bytes(certificate + b"\n")
                historical_command = [
                    "openssl", "verify", "-CAfile", str(trusted_ca_file),
                    "-untrusted", str(chain_path), "-CRLfile", str(historical_tsa_crl_file),
                    "-crl_check", "-policy_check", "-attime", attime, str(target_path),
                ]
                try:
                    historical = _run_bounded_process(
                        historical_command, check=False, capture_output=True,
                        text=True, timeout=20,
                    )
                except (OSError, subprocess.TimeoutExpired) as exc:
                    raise RegistryHistoryError("historical_tsa_revocation_check_unavailable") from exc
                if historical.returncode != 0:
                    raise RegistryHistoryError("historical_tsa_revocation_or_crl_verification_failed")

                current_command = [
                    "openssl", "verify", "-CAfile", str(trusted_ca_file),
                    "-untrusted", str(chain_path), "-CRLfile", str(current_tsa_crl_file),
                    "-crl_check", "-policy_check", "-no_check_time", str(target_path),
                ]
                try:
                    current = _run_bounded_process(
                        current_command, check=False, capture_output=True,
                        text=True, timeout=20,
                    )
                except (OSError, subprocess.TimeoutExpired) as exc:
                    raise RegistryHistoryError("current_tsa_revocation_check_unavailable") from exc
                if current.returncode != 0:
                    raise RegistryHistoryError("current_tsa_certificate_or_intermediate_revoked_or_crl_invalid")
            revocation_status = "historical_and_current_crl_verified_for_tsa_and_intermediates"

    return {
        "status": "verified",
        "gen_time": generation_time.isoformat(),
        "verification": "openssl_ts_verify_with_host_supplied_ca_at_authenticated_gen_time",
        "tsa_revocation": revocation_status,
    }

def verify_history_anchor(
    records: list[dict[str, Any]],
    anchor: dict[str, Any],
    trusted_public_key: Path,
    trusted_anchor_key_id: str,
    expected_log_id: str,
    timestamp_response: Path | None = None,
    timestamp_ca_file: Path | None = None,
    timestamp_untrusted_chain_file: Path | None = None,
    historical_tsa_crl_file: Path | None = None,
    current_tsa_crl_file: Path | None = None,
    require_tsa_revocation: bool = False,
    now: datetime | None = None,
    trust_snapshot: RFC3161TrustSnapshot | None = None,
) -> dict[str, Any]:
    """Verify a signed history checkpoint and, optionally, its RFC 3161 timestamp."""

    if not isinstance(anchor, dict) or set(anchor) != {
        "anchor_version", "log_id", "anchor_key_id", "anchored_at", "checkpoint", "signature"
    }:
        raise RegistryHistoryError("invalid_history_anchor_fields")
    if anchor.get("anchor_version") != "1.0":
        raise RegistryHistoryError("unsupported_history_anchor_version")
    if not isinstance(trusted_anchor_key_id, str) or not trusted_anchor_key_id:
        raise RegistryHistoryError("trusted_history_anchor_key_id_required")
    if not isinstance(expected_log_id, str) or not expected_log_id.strip():
        raise RegistryHistoryError("trusted_history_log_id_required")
    if anchor.get("anchor_key_id") != trusted_anchor_key_id:
        raise RegistryHistoryError("untrusted_history_anchor_key_id")
    log_id = anchor.get("log_id")
    checkpoint = anchor.get("checkpoint")
    anchored_at = anchor.get("anchored_at")
    anchor_key_id = anchor.get("anchor_key_id")
    if not isinstance(log_id, str) or not isinstance(checkpoint, dict) or not isinstance(anchored_at, str) or not isinstance(anchor_key_id, str):
        raise RegistryHistoryError("invalid_history_anchor_statement_fields")
    if log_id != expected_log_id:
        raise RegistryHistoryError("untrusted_history_anchor_log_id")
    statement = build_history_anchor_statement(
        log_id, checkpoint, anchored_at, anchor_key_id
    )
    signature_text = anchor.get("signature")
    if not isinstance(signature_text, str) or not signature_text:
        raise RegistryHistoryError("history_anchor_signature_required")
    try:
        signature = base64.b64decode(signature_text, validate=True)
    except ValueError as exc:
        raise RegistryHistoryError("history_anchor_signature_invalid_base64") from exc
    if not isinstance(trusted_public_key, Path):
        raise RegistryHistoryError("trusted_history_anchor_public_key_unavailable")
    try:
        trusted_key_bytes = read_regular_file(
            trusted_public_key.parent, trusted_public_key.name,
            max_bytes=1024 * 1024,
        )
    except (OSError, SafeFileError) as exc:
        raise RegistryHistoryError("trusted_history_anchor_public_key_unavailable") from exc
    with tempfile.TemporaryDirectory(prefix="history-anchor-") as temp_dir:
        statement_path = Path(temp_dir) / "anchor.json"
        signature_path = Path(temp_dir) / "anchor.sig"
        trusted_key_path = Path(temp_dir) / "trusted-anchor-public-key.pem"
        statement_bytes = canonical_json_bytes(statement)
        statement_path.write_bytes(statement_bytes)
        signature_path.write_bytes(signature)
        trusted_key_path.write_bytes(trusted_key_bytes)
        try:
            completed = _run_bounded_process(
                ["openssl", "pkeyutl", "-verify", "-pubin", "-inkey",
                 str(trusted_key_path), "-rawin", "-in", str(statement_path),
                 "-sigfile", str(signature_path)],
                check=False, capture_output=True, text=True, timeout=15,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise RegistryHistoryError("history_anchor_verifier_unavailable") from exc
        if completed.returncode != 0:
            raise RegistryHistoryError("history_anchor_signature_verification_failed")

    if (timestamp_response is None) != (timestamp_ca_file is None):
        raise RegistryHistoryError("timestamp_response_and_ca_must_be_supplied_together")
    if (historical_tsa_crl_file is not None or current_tsa_crl_file is not None):
        if timestamp_response is None:
            raise RegistryHistoryError("tsa_crls_require_timestamp_response")
    if require_tsa_revocation and timestamp_response is None:
        raise RegistryHistoryError("tsa_revocation_requires_trusted_timestamp")
    timestamp_report: dict[str, str] | None = None
    if timestamp_response is not None and timestamp_ca_file is not None:
        # Timestamp the Ed25519 signature itself, not only its public statement.
        # This proves that this exact signature value existed by the TSA genTime.
        timestamp_report = verify_rfc3161_timestamp(
            signature, timestamp_response, timestamp_ca_file,
            timestamp_untrusted_chain_file,
            historical_tsa_crl_file,
            current_tsa_crl_file,
            require_tsa_revocation,
            now,
            trust_snapshot,
        )
        anchored_time = _parse_history_event_time(anchored_at)
        timestamp_time = _parse_history_event_time(timestamp_report["gen_time"])
        # RFC 3161 genTime is commonly encoded at whole-second precision.
        # Compare at that same precision so fractional seconds in the signed
        # anchor assertion do not make a same-second timestamp appear earlier.
        if int(anchored_time.timestamp()) > int(timestamp_time.timestamp()):
            raise RegistryHistoryError("history_anchor_anchored_at_after_tsa_gen_time")
    history_report = verify_registry_history(records, statement["checkpoint"])
    return {
        "status": "signed_checkpoint_verified",
        "log_id": statement["log_id"],
        "anchor_key_id": trusted_anchor_key_id,
        "anchored_at": statement["anchored_at"],
        "timestamp": timestamp_report,
        "checkpoint": statement["checkpoint"],
        "history": history_report,
        "limitations": [
            "The anchor signature authenticates the checkpoint statement and proves key possession.",
            "Only a verified RFC 3161 response supplies an independently trusted generation time.",
            "The host must retain the timestamp response and trust bundle independently.",
            "A valid signature and timestamp do not prove that the underlying lifecycle events are truthful.",
        ],
    }




def _parse_history_event_time(value: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise RegistryHistoryError("invalid_effective_at") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise RegistryHistoryError("effective_at_must_include_timezone")
    return parsed


def verify_registry_history(
    records: list[dict[str, Any]],
    checkpoint: dict[str, Any],
    registry_snapshots: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Verify event ordering, lifecycle transitions, hash links, and external checkpoint."""
    if not isinstance(records, list) or not isinstance(checkpoint, dict):
        raise RegistryHistoryError("history_and_checkpoint_must_be_objects")
    if set(checkpoint) != {"event_count", "head_sha256"}:
        raise RegistryHistoryError("invalid_history_checkpoint_fields")
    expected_count = checkpoint.get("event_count")
    expected_head = checkpoint.get("head_sha256")
    if not isinstance(expected_count, int) or isinstance(expected_count, bool) or expected_count < 0:
        raise RegistryHistoryError("invalid_checkpoint_event_count")
    if not isinstance(expected_head, str) or not _SHA256.fullmatch(expected_head):
        raise RegistryHistoryError("invalid_checkpoint_head_sha256")
    if len(records) != expected_count:
        raise RegistryHistoryError("history_event_count_checkpoint_mismatch")

    previous = GENESIS_HASH
    event_ids: set[str] = set()
    lifecycle: dict[str, str] = {}
    events: list[dict[str, Any]] = []
    previous_effective_at: datetime | None = None
    for index, record in enumerate(records, start=1):
        if not isinstance(record, dict) or set(record) != {
            "sequence", "previous_event_sha256", "event", "event_sha256"
        }:
            raise RegistryHistoryError("invalid_history_record_fields")
        sequence = record.get("sequence")
        if (
            not isinstance(sequence, int)
            or isinstance(sequence, bool)
            or sequence != index
        ):
            raise RegistryHistoryError("history_sequence_mismatch")
        if record.get("previous_event_sha256") != previous:
            raise RegistryHistoryError("history_previous_hash_mismatch")
        event = _validate_event(record.get("event"))
        effective_at = _parse_history_event_time(event["effective_at"])
        if previous_effective_at is not None and effective_at < previous_effective_at:
            raise RegistryHistoryError("history_effective_at_order_mismatch")
        previous_effective_at = effective_at
        event_id = event["event_id"]
        if event_id in event_ids:
            raise RegistryHistoryError("duplicate_history_event_id")
        event_ids.add(event_id)
        key_id = event["key_id"]
        action = event["action"]
        state = lifecycle.get(key_id)
        if action == "key_added":
            if state is not None:
                raise RegistryHistoryError("key_added_after_existing_lifecycle")
            lifecycle[key_id] = "active"
        elif action == "key_retired":
            if state != "active":
                raise RegistryHistoryError("key_retired_without_active_key")
            lifecycle[key_id] = "retired"
        elif action == "key_revoked":
            if state not in {"active", "retired"}:
                raise RegistryHistoryError("key_revoked_without_registered_key")
            lifecycle[key_id] = "revoked"
        elif action == "key_rotated":
            if state != "active":
                raise RegistryHistoryError("key_rotated_without_active_key")
            replacement = event["replacement_key_id"]
            if lifecycle.get(replacement) is not None:
                raise RegistryHistoryError("replacement_key_already_registered")
            lifecycle[key_id] = "retired"
            lifecycle[replacement] = "active"
        body = {
            "sequence": index,
            "previous_event_sha256": previous,
            "event": event,
        }
        actual_hash = sha256_bytes(canonical_json_bytes(body))
        if record.get("event_sha256") != actual_hash:
            raise RegistryHistoryError("history_event_hash_mismatch")
        previous = actual_hash
        events.append(event)

    if previous != expected_head:
        raise RegistryHistoryError("history_head_checkpoint_mismatch")
    snapshot_report = None
    if registry_snapshots is not None:
        snapshot_report = verify_registry_history_snapshots(events, registry_snapshots)
    return {
        "status": "verified",
        "event_count": len(records),
        "head_sha256": previous,
        "events": events,
        "key_lifecycle": lifecycle,
        "snapshot_verification": snapshot_report,
        "limitations": [
            "The history is tamper-evident only relative to an independently authenticated checkpoint.",
            "The helper does not enforce append-only storage or authenticate the registry snapshot.",
            "The host must retain checkpoints and history through a separate trusted channel.",
        ],
    }
