from __future__ import annotations

import base64
import copy
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
import subprocess
import sys
import time
import tempfile
import unittest
from pathlib import Path
from typing import Any
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding
from cryptography.x509.oid import ObjectIdentifier
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "TESTS"))
from local_tsa_fixture import LocalRfc3161TSA  # noqa: E402
import trust_registry_history  # noqa: E402
from trust_registry_history import (  # noqa: E402
    GENESIS_HASH,
    _read_bounded_file,
    _read_der_tlv,
    _decode_der_oid,
    _run_bounded_process,
    _enforce_pem_block_limit,
    _extract_pem_blocks,
    _validate_crl_required_extensions,
    _validate_crl_signature_algorithm_identifiers,
    RegistryHistoryError,
    _make_rfc3161_trust_snapshot_from_pinned_paths,
    build_history_checkpoint,
    build_history_record,
    build_history_anchor_statement,
    registry_snapshot_sha256,
    verify_registry_history,
    verify_history_anchor,
    verify_rfc3161_timestamp,
)


class TrustRegistryHistoryTests(unittest.TestCase):
    @staticmethod
    def _mutate_tsa_crl_distribution_points_certificate(
        tsa: LocalRfc3161TSA, *, duplicate_extension: bool
    ) -> bytes:
        """Return a correctly CA-signed TSA certificate with a malformed or duplicate CRL DP."""
        original = x509.load_pem_x509_certificate(tsa.tsa_cert.read_bytes())
        der = original.public_bytes(serialization.Encoding.DER)

        def read_tlv(data: bytes, offset: int) -> tuple[int, int, int]:
            if offset < 0 or offset + 2 > len(data):
                raise AssertionError("truncated certificate DER")
            tag = data[offset]
            if tag & 0x1F == 0x1F:
                raise AssertionError("unexpected high-tag-number DER")
            cursor = offset + 1
            first_length = data[cursor]
            cursor += 1
            if first_length < 0x80:
                length = first_length
            else:
                count = first_length & 0x7F
                if count == 0 or count > 4 or cursor + count > len(data):
                    raise AssertionError("invalid certificate DER length")
                length = int.from_bytes(data[cursor:cursor + count], "big")
                cursor += count
            end = cursor + length
            if end > len(data):
                raise AssertionError("truncated certificate DER value")
            return tag, cursor, end

        def encode_tlv(tag: int, value: bytes) -> bytes:
            length = len(value)
            if length < 0x80:
                encoded_length = bytes((length,))
            else:
                raw_length = length.to_bytes((length.bit_length() + 7) // 8, "big")
                encoded_length = bytes((0x80 | len(raw_length),)) + raw_length
            return bytes((tag,)) + encoded_length + value

        def children(data: bytes, start: int, end: int) -> list[bytes]:
            values: list[bytes] = []
            offset = start
            while offset < end:
                _, _, item_end = read_tlv(data, offset)
                values.append(data[offset:item_end])
                offset = item_end
            if offset != end:
                raise AssertionError("misaligned certificate DER children")
            return values

        outer_tag, outer_start, outer_end = read_tlv(der, 0)
        if outer_tag != 0x30 or outer_end != len(der):
            raise AssertionError("invalid Certificate sequence")
        outer_fields = children(der, outer_start, outer_end)
        if len(outer_fields) != 3:
            raise AssertionError("unexpected Certificate field count")
        tbs = outer_fields[0]
        tbs_tag, tbs_start, tbs_end = read_tlv(tbs, 0)
        if tbs_tag != 0x30 or tbs_end != len(tbs):
            raise AssertionError("invalid TBSCertificate sequence")
        tbs_fields = children(tbs, tbs_start, tbs_end)

        extension_index = next(
            (index for index, field in enumerate(tbs_fields) if field[0] == 0xA3),
            None,
        )
        if extension_index is None:
            raise AssertionError("TSA certificate has no extensions")
        explicit = tbs_fields[extension_index]
        _, explicit_start, explicit_end = read_tlv(explicit, 0)
        extension_sequence = explicit[explicit_start:explicit_end]
        sequence_tag, sequence_start, sequence_end = read_tlv(extension_sequence, 0)
        if sequence_tag != 0x30 or sequence_end != len(extension_sequence):
            raise AssertionError("invalid Extensions sequence")
        extensions = children(extension_sequence, sequence_start, sequence_end)
        crl_dp_oid = b"\x06\x03\x55\x1d\x1f"
        matches = [
            index for index, extension in enumerate(extensions)
            if extension.startswith(b"\x30") and crl_dp_oid in extension[:12]
        ]
        if len(matches) != 1:
            raise AssertionError("expected exactly one CRL Distribution Points extension")
        target = extensions[matches[0]]

        if duplicate_extension:
            extensions.append(target)
        else:
            ext_tag, ext_start, ext_end = read_tlv(target, 0)
            if ext_tag != 0x30 or ext_end != len(target):
                raise AssertionError("invalid Extension sequence")
            ext_fields = children(target, ext_start, ext_end)
            if len(ext_fields) not in (2, 3) or not ext_fields[0].startswith(crl_dp_oid):
                raise AssertionError("unexpected CRL Distribution Points Extension")
            ext_fields[-1] = encode_tlv(0x04, b"\x30\x80")
            extensions[matches[0]] = encode_tlv(0x30, b"".join(ext_fields))

        rebuilt_extensions = encode_tlv(0x30, b"".join(extensions))
        rebuilt_explicit = encode_tlv(0xA3, rebuilt_extensions)
        tbs_fields[extension_index] = rebuilt_explicit
        rebuilt_tbs = encode_tlv(0x30, b"".join(tbs_fields))

        ca_key = serialization.load_pem_private_key(
            tsa.ca_key.read_bytes(), password=None
        )
        signature = ca_key.sign(
            rebuilt_tbs, padding.PKCS1v15(), hashes.SHA256()
        )
        rebuilt_certificate = encode_tlv(
            0x30,
            rebuilt_tbs + outer_fields[1] + encode_tlv(0x03, b"\x00" + signature),
        )
        return rebuilt_certificate

    def _assert_tsa_crl_distribution_points_certificate_rejected(
        self, *, duplicate_extension: bool
    ) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            tsa = LocalRfc3161TSA(root, tsa_crl_reasons="keyCompromise")
            data = b"malformed and duplicate certificate CRL DP extensions must fail closed"
            response = tsa.issue(data)
            original = x509.load_pem_x509_certificate(tsa.tsa_cert.read_bytes())
            original_der = original.public_bytes(serialization.Encoding.DER)
            mutated_der = self._mutate_tsa_crl_distribution_points_certificate(
                tsa, duplicate_extension=duplicate_extension
            )
            response_bytes = LocalRfc3161TSA._replace_der_certificate(
                response.read_bytes(), original_der, mutated_der
            )
            response.write_bytes(response_bytes)
            current_crl = tsa.generate_crl(root / "current.crl")

            with self.assertRaisesRegex(
                RegistryHistoryError,
                "rfc3161_signer_chain_resolution_failed|tsa_certificate_inspection_failed|tsa_certificate_duplicate_crl_distribution_points",
            ):
                verify_rfc3161_timestamp(
                    data,
                    response,
                    tsa.ca_cert,
                    tsa.tsa_cert,
                    historical_tsa_crl_file=tsa.historical_crl,
                    current_tsa_crl_file=current_crl,
                    require_tsa_revocation=True,
                    now=datetime.now(timezone.utc),
                )

    def test_rfc3161_rejects_malformed_certificate_crl_distribution_points_der(self) -> None:
        self._assert_tsa_crl_distribution_points_certificate_rejected(
            duplicate_extension=False
        )

    def test_rfc3161_rejects_duplicate_certificate_crl_distribution_points_oid(self) -> None:
        self._assert_tsa_crl_distribution_points_certificate_rejected(
            duplicate_extension=True
        )

    def _validate_test_crl_extensions(self, text: str) -> None:
        _validate_crl_required_extensions(
            "        Version 2 (0x1)\n" + text, "test"
        )

    def _write_unknown_critical_crl(
        self,
        tsa: LocalRfc3161TSA,
        destination: Path,
        *,
        entry_extension: bool,
    ) -> Path:
        """Create a valid CA-signed CRL with one unknown critical extension."""
        now = datetime.now(timezone.utc)
        ca_certificate = x509.load_pem_x509_certificate(tsa.ca_cert.read_bytes())
        ca_private_key = serialization.load_pem_private_key(
            tsa.ca_key.read_bytes(), password=None
        )
        builder = (
            x509.CertificateRevocationListBuilder()
            .issuer_name(ca_certificate.subject)
            .last_update(now - timedelta(minutes=5))
            .next_update(now + timedelta(days=2))
            .add_extension(
                x509.AuthorityKeyIdentifier.from_issuer_public_key(
                    ca_certificate.public_key()
                ),
                critical=False,
            )
            .add_extension(x509.CRLNumber(2001), critical=False)
        )
        unknown_oid = ObjectIdentifier("1.2.3.4.999.1")
        unknown_extension = x509.UnrecognizedExtension(unknown_oid, b"\x05\x00")
        if entry_extension:
            tsa_certificate = x509.load_pem_x509_certificate(tsa.tsa_cert.read_bytes())
            revoked = (
                x509.RevokedCertificateBuilder()
                .serial_number(tsa_certificate.serial_number)
                .revocation_date(now - timedelta(minutes=2))
                .add_extension(unknown_extension, critical=True)
                .build()
            )
            builder = builder.add_revoked_certificate(revoked)
        else:
            builder = builder.add_extension(unknown_extension, critical=True)
        crl = builder.sign(private_key=ca_private_key, algorithm=hashes.SHA256())
        destination.write_bytes(crl.public_bytes(serialization.Encoding.PEM))
        return destination

    def _assert_unknown_critical_crl_rejected(
        self, *, entry_extension: bool
    ) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            tsa = LocalRfc3161TSA(root)
            data = b"unknown critical CRL extensions must fail closed"
            response = tsa.issue(data)
            historical_crl = self._write_unknown_critical_crl(
                tsa, root / "historical-unknown-critical.crl",
                entry_extension=entry_extension,
            )
            current_crl = root / "current-unknown-critical.crl"
            current_crl.write_bytes(historical_crl.read_bytes())

            real_run = trust_registry_history._run_bounded_process
            verifier_stderr: list[str] = []

            def capture_crl_verifier(command, *args, **kwargs):
                result = real_run(command, *args, **kwargs)
                if command[:2] == ["openssl", "verify"] and "-CRLfile" in command:
                    verifier_stderr.append(result.stderr or "")
                return result

            with patch(
                "trust_registry_history._run_bounded_process",
                side_effect=capture_crl_verifier,
            ):
                with self.assertRaisesRegex(
                    RegistryHistoryError,
                    "historical_tsa_revocation_or_crl_verification_failed",
                ):
                    verify_rfc3161_timestamp(
                        data,
                        response,
                        tsa.ca_cert,
                        historical_tsa_crl_file=historical_crl,
                        current_tsa_crl_file=current_crl,
                        require_tsa_revocation=True,
                        now=datetime.now(timezone.utc),
                    )
            self.assertTrue(
                verifier_stderr,
                "OpenSSL CRL verification was not reached",
            )
            self.assertRegex(
                "\n".join(verifier_stderr).lower(),
                r"unhandled critical.*extension|unhandled critical extension",
            )

    def test_rfc3161_current_crl_rejects_retirement_reason_with_earlier_invalidity_date(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            tsa = LocalRfc3161TSA(root)
            data = b"current CRL retirement reason remains revoked under strict policy"
            response = tsa.issue(data)
            clean_current_crl = tsa.generate_crl(root / "current-clean.crl")

            accepted = verify_rfc3161_timestamp(
                data,
                response,
                tsa.ca_cert,
                tsa.tsa_cert,
                historical_tsa_crl_file=tsa.historical_crl,
                current_tsa_crl_file=clean_current_crl,
                require_tsa_revocation=True,
                now=datetime.now(timezone.utc),
            )
            self.assertEqual(accepted["status"], "verified")
            generation_time = datetime.fromisoformat(
                accepted["gen_time"].replace("Z", "+00:00")
            )

            # Make the current CRL's revocationDate strictly later than genTime,
            # while invalidityDate records an earlier suspected invalidity.
            target = generation_time.replace(microsecond=0) + timedelta(seconds=2)
            wait_seconds = (target - datetime.now(timezone.utc)).total_seconds()
            if wait_seconds > 0:
                time.sleep(wait_seconds)
            now = datetime.now(timezone.utc)
            revocation_date = now - timedelta(seconds=1)
            self.assertGreater(revocation_date, generation_time)

            tsa_certificate = x509.load_pem_x509_certificate(
                tsa.tsa_cert.read_bytes()
            )
            ca_certificate = x509.load_pem_x509_certificate(
                tsa.ca_cert.read_bytes()
            )
            ca_private_key = serialization.load_pem_private_key(
                tsa.ca_key.read_bytes(), password=None
            )
            revoked_entry = (
                x509.RevokedCertificateBuilder()
                .serial_number(tsa_certificate.serial_number)
                .revocation_date(revocation_date)
                .add_extension(
                    x509.CRLReason(x509.ReasonFlags.cessation_of_operation),
                    critical=False,
                )
                .add_extension(
                    x509.InvalidityDate(generation_time - timedelta(minutes=5)),
                    critical=False,
                )
                .build()
            )
            current_crl = (
                x509.CertificateRevocationListBuilder()
                .issuer_name(ca_certificate.subject)
                .last_update(now - timedelta(seconds=1))
                .next_update(now + timedelta(days=2))
                .add_extension(
                    x509.AuthorityKeyIdentifier.from_issuer_public_key(
                        ca_certificate.public_key()
                    ),
                    critical=False,
                )
                .add_extension(x509.CRLNumber(5000), critical=False)
                .add_revoked_certificate(revoked_entry)
                .sign(private_key=ca_private_key, algorithm=hashes.SHA256())
            )
            current_crl_path = root / "current-retirement-reason.crl"
            current_crl_path.write_bytes(
                current_crl.public_bytes(serialization.Encoding.PEM)
            )

            with self.assertRaisesRegex(
                RegistryHistoryError,
                "current_tsa_certificate_or_intermediate_revoked_or_crl_invalid",
            ):
                verify_rfc3161_timestamp(
                    data,
                    response,
                    tsa.ca_cert,
                    tsa.tsa_cert,
                    historical_tsa_crl_file=tsa.historical_crl,
                    current_tsa_crl_file=current_crl_path,
                    require_tsa_revocation=True,
                    now=now,
                )

    def test_rfc3161_current_crl_rejects_unknown_reason_code(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            tsa = LocalRfc3161TSA(root)
            data = b"unknown CRL reason codes must not make a revoked TSA valid"
            response = tsa.issue(data)
            now = datetime.now(timezone.utc)
            tsa_certificate = x509.load_pem_x509_certificate(
                tsa.tsa_cert.read_bytes()
            )
            ca_certificate = x509.load_pem_x509_certificate(
                tsa.ca_cert.read_bytes()
            )
            ca_private_key = serialization.load_pem_private_key(
                tsa.ca_key.read_bytes(), password=None
            )
            historical_crl = x509.load_pem_x509_crl(
                tsa.historical_crl.read_bytes()
            )
            historical_crl_number = historical_crl.extensions.get_extension_for_class(
                x509.CRLNumber
            ).value.crl_number
            # CRLReason is an ASN.1 ENUMERATED extension. Value 11 is not
            # assigned by RFC 5280; OpenSSL must not interpret it as
            # removeFromCRL or otherwise treat the matching serial as valid.
            unknown_reason = x509.UnrecognizedExtension(
                ObjectIdentifier("2.5.29.21"), b"\x0a\x01\x0b"
            )
            revoked_entry = (
                x509.RevokedCertificateBuilder()
                .serial_number(tsa_certificate.serial_number)
                .revocation_date(now - timedelta(minutes=2))
                .add_extension(unknown_reason, critical=False)
                .build()
            )
            current_crl = (
                x509.CertificateRevocationListBuilder()
                .issuer_name(ca_certificate.subject)
                .last_update(now)
                .next_update(now + timedelta(days=2))
                .add_extension(
                    x509.AuthorityKeyIdentifier.from_issuer_public_key(
                        ca_certificate.public_key()
                    ),
                    critical=False,
                )
                .add_extension(
                    x509.CRLNumber(historical_crl_number + 1), critical=False
                )
                .add_revoked_certificate(revoked_entry)
                .sign(private_key=ca_private_key, algorithm=hashes.SHA256())
            )
            current_crl_path = root / "current-unknown-reason-code.crl"
            current_crl_path.write_bytes(
                current_crl.public_bytes(serialization.Encoding.PEM)
            )

            real_run = trust_registry_history._run_bounded_process
            current_crl_stderr: list[str] = []

            def capture_current_crl_verifier(command, *args, **kwargs):
                result = real_run(command, *args, **kwargs)
                if (
                    command[:2] == ["openssl", "verify"]
                    and "-CRLfile" in command
                    and "-no_check_time" in command
                ):
                    current_crl_stderr.append(result.stderr or "")
                return result

            with patch(
                "trust_registry_history._run_bounded_process",
                side_effect=capture_current_crl_verifier,
            ):
                with self.assertRaisesRegex(
                    RegistryHistoryError,
                    "current_tsa_certificate_or_intermediate_revoked_or_crl_invalid",
                ):
                    verify_rfc3161_timestamp(
                        data,
                        response,
                        tsa.ca_cert,
                        tsa.tsa_cert,
                        historical_tsa_crl_file=tsa.historical_crl,
                        current_tsa_crl_file=current_crl_path,
                        require_tsa_revocation=True,
                        now=now,
                    )

            self.assertTrue(
                current_crl_stderr,
                "OpenSSL current-CRL verification was not reached",
            )
            self.assertRegex(
                "\n".join(current_crl_stderr).lower(),
                r"error 23 .*certificate revoked",
            )

    def test_rfc3161_rejects_crl_issuer_without_crl_sign_key_usage(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            tsa = LocalRfc3161TSA(root)
            data = b"CRL issuer certificate must authorize CRL signing"
            response = tsa.issue(data)
            ca_certificate = x509.load_pem_x509_certificate(
                tsa.ca_cert.read_bytes()
            )
            ca_private_key = serialization.load_pem_private_key(
                tsa.ca_key.read_bytes(), password=None
            )

            # Preserve the trusted CA identity and signing key while removing
            # only cRLSign. The TSA certificate and CRLs remain correctly
            # signed, so the failure must occur at CRL issuer authorization.
            replacement_builder = (
                x509.CertificateBuilder()
                .subject_name(ca_certificate.subject)
                .issuer_name(ca_certificate.issuer)
                .public_key(ca_certificate.public_key())
                .serial_number(ca_certificate.serial_number)
                .not_valid_before(ca_certificate.not_valid_before_utc)
                .not_valid_after(ca_certificate.not_valid_after_utc)
            )
            for extension in ca_certificate.extensions:
                if isinstance(extension.value, x509.KeyUsage):
                    replacement_builder = replacement_builder.add_extension(
                        x509.KeyUsage(
                            digital_signature=False,
                            content_commitment=False,
                            key_encipherment=False,
                            data_encipherment=False,
                            key_agreement=False,
                            key_cert_sign=True,
                            crl_sign=False,
                            encipher_only=None,
                            decipher_only=None,
                        ),
                        critical=extension.critical,
                    )
                else:
                    replacement_builder = replacement_builder.add_extension(
                        extension.value, critical=extension.critical
                    )
            replacement_ca = replacement_builder.sign(
                private_key=ca_private_key, algorithm=hashes.SHA256()
            )
            tsa.ca_cert.write_bytes(
                replacement_ca.public_bytes(serialization.Encoding.PEM)
            )
            current_crl = tsa.generate_crl(root / "current-no-crl-sign.crl")
            # The verification clock must not precede this freshly issued CRL's
            # lastUpdate value; otherwise OpenSSL rejects it as not-yet-valid
            # before reaching the intended historical cRLSign authorization check.
            now = datetime.now(timezone.utc)

            real_run = trust_registry_history._run_bounded_process
            historical_crl_stderr: list[str] = []

            def capture_historical_crl_verifier(command, *args, **kwargs):
                result = real_run(command, *args, **kwargs)
                if (
                    command[:2] == ["openssl", "verify"]
                    and "-CRLfile" in command
                    and "-attime" in command
                    and "-no_check_time" not in command
                ):
                    historical_crl_stderr.append(result.stderr or "")
                return result

            with patch(
                "trust_registry_history._run_bounded_process",
                side_effect=capture_historical_crl_verifier,
            ):
                with self.assertRaisesRegex(
                    RegistryHistoryError,
                    "historical_tsa_revocation_or_crl_verification_failed",
                ):
                    verify_rfc3161_timestamp(
                        data,
                        response,
                        tsa.ca_cert,
                        tsa.tsa_cert,
                        historical_tsa_crl_file=tsa.historical_crl,
                        current_tsa_crl_file=current_crl,
                        require_tsa_revocation=True,
                        now=now,
                    )

            self.assertTrue(
                historical_crl_stderr,
                "OpenSSL historical CRL verification was not reached",
            )
            self.assertRegex(
                "\\n".join(historical_crl_stderr).lower(),
                r"key usage does not include crl signing",
            )

    @staticmethod
    def _crl_with_rewritten_revoked_serial(
        crl_der: bytes, private_key: Any, serial_content: bytes
    ) -> bytes:
        """Rewrite a revoked-entry serial INTEGER and re-sign the CRL."""
        def read_tlv(data: bytes, offset: int) -> tuple[int, int, int]:
            if offset < 0 or offset + 2 > len(data):
                raise AssertionError("truncated CRL DER")
            tag = data[offset]
            cursor = offset + 1
            first_length = data[cursor]
            cursor += 1
            if first_length < 0x80:
                length = first_length
            else:
                count = first_length & 0x7F
                if count == 0 or count > 4 or cursor + count > len(data):
                    raise AssertionError("invalid CRL DER length")
                length = int.from_bytes(data[cursor:cursor + count], "big")
                cursor += count
            end = cursor + length
            if end > len(data):
                raise AssertionError("truncated CRL DER value")
            return tag, cursor, end

        def encode_tlv(tag: int, value: bytes) -> bytes:
            length = len(value)
            if length < 0x80:
                encoded_length = bytes((length,))
            else:
                raw = length.to_bytes((length.bit_length() + 7) // 8, "big")
                encoded_length = bytes((0x80 | len(raw),)) + raw
            return bytes((tag,)) + encoded_length + value

        def split_children(data: bytes, start: int, end: int) -> list[bytes]:
            result: list[bytes] = []
            offset = start
            while offset < end:
                _, _, child_end = read_tlv(data, offset)
                result.append(data[offset:child_end])
                offset = child_end
            if offset != end:
                raise AssertionError("misaligned CRL DER children")
            return result

        outer_tag, outer_start, outer_end = read_tlv(crl_der, 0)
        if outer_tag != 0x30 or outer_end != len(crl_der):
            raise AssertionError("invalid CertificateList")
        outer_fields = split_children(crl_der, outer_start, outer_end)
        if len(outer_fields) != 3:
            raise AssertionError("unexpected CertificateList fields")
        tbs = outer_fields[0]
        tbs_tag, tbs_start, tbs_end = read_tlv(tbs, 0)
        if tbs_tag != 0x30 or tbs_end != len(tbs):
            raise AssertionError("invalid TBSCertList")
        fields = split_children(tbs, tbs_start, tbs_end)

        offset = 1 if fields[0][0] == 0x02 else 0
        offset += 3  # signature, issuer, thisUpdate
        if fields[offset][0] in (0x17, 0x18):
            offset += 1  # optional nextUpdate
        if offset >= len(fields) or fields[offset][0] != 0x30:
            raise AssertionError("CRL has no revokedCertificates sequence")

        _, entries_start, entries_end = read_tlv(fields[offset], 0)
        entries = split_children(fields[offset], entries_start, entries_end)
        if not entries:
            raise AssertionError("CRL has no revoked entries")
        entry_tag, entry_start, entry_end = read_tlv(entries[0], 0)
        if entry_tag != 0x30:
            raise AssertionError("invalid revoked entry")
        entry_fields = split_children(entries[0], entry_start, entry_end)
        serial_tag, _, _ = read_tlv(entry_fields[0], 0)
        if serial_tag != 0x02:
            raise AssertionError("revoked entry has no serial INTEGER")
        entry_fields[0] = encode_tlv(0x02, serial_content)
        entries[0] = encode_tlv(0x30, b"".join(entry_fields))
        fields[offset] = encode_tlv(0x30, b"".join(entries))
        rebuilt_tbs = encode_tlv(0x30, b"".join(fields))

        signature = private_key.sign(
            rebuilt_tbs, padding.PKCS1v15(), hashes.SHA256()
        )
        signature_bit_string = encode_tlv(0x03, b"\x00" + signature)
        return encode_tlv(
            0x30, rebuilt_tbs + outer_fields[1] + signature_bit_string
        )

    def _assert_rfc3161_rejects_nonpositive_crl_serial(
        self, serial_content: bytes, expected_error: str
    ) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            tsa = LocalRfc3161TSA(root)
            data = b"CRL revoked entry serial numbers must be positive"
            response = tsa.issue(data)
            now = datetime.now(timezone.utc)
            tsa_certificate = x509.load_pem_x509_certificate(
                tsa.tsa_cert.read_bytes()
            )
            ca_certificate = x509.load_pem_x509_certificate(
                tsa.ca_cert.read_bytes()
            )
            ca_private_key = serialization.load_pem_private_key(
                tsa.ca_key.read_bytes(), password=None
            )
            revoked_entry = (
                x509.RevokedCertificateBuilder()
                .serial_number(tsa_certificate.serial_number)
                .revocation_date(now - timedelta(minutes=2))
                .build()
            )
            crl = (
                x509.CertificateRevocationListBuilder()
                .issuer_name(ca_certificate.subject)
                .last_update(now - timedelta(minutes=5))
                .next_update(now + timedelta(days=2))
                .add_extension(
                    x509.AuthorityKeyIdentifier.from_issuer_public_key(
                        ca_certificate.public_key()
                    ),
                    critical=False,
                )
                .add_extension(x509.CRLNumber(9001), critical=False)
                .add_revoked_certificate(revoked_entry)
                .sign(private_key=ca_private_key, algorithm=hashes.SHA256())
            )
            malformed_der = self._crl_with_rewritten_revoked_serial(
                crl.public_bytes(serialization.Encoding.DER),
                ca_private_key,
                serial_content,
            )
            encoded = base64.b64encode(malformed_der)
            pem = (
                b"-----BEGIN X509 CRL-----\n"
                + b"\n".join(encoded[i:i + 64] for i in range(0, len(encoded), 64))
                + b"\n-----END X509 CRL-----\n"
            )
            historical_crl = root / "historical-nonpositive-serial.crl"
            current_crl = root / "current-nonpositive-serial.crl"
            historical_crl.write_bytes(pem)
            current_crl.write_bytes(pem)

            with self.assertRaisesRegex(RegistryHistoryError, expected_error):
                verify_rfc3161_timestamp(
                    data,
                    response,
                    tsa.ca_cert,
                    tsa.tsa_cert,
                    historical_tsa_crl_file=historical_crl,
                    current_tsa_crl_file=current_crl,
                    require_tsa_revocation=True,
                    now=now,
                )

    def test_rfc3161_rejects_zero_serial_in_crl_revoked_entry(self) -> None:
        self._assert_rfc3161_rejects_nonpositive_crl_serial(
            b"\x00", "historical_tsa_crl_revoked_serial_invalid"
        )

    def test_rfc3161_rejects_negative_serial_in_crl_revoked_entry(self) -> None:
        self._assert_rfc3161_rejects_nonpositive_crl_serial(
            b"\x80", "historical_tsa_crl_revoked_serial_invalid"
        )

    def test_rfc3161_rejects_duplicate_serial_remove_from_crl_before_openssl(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            tsa = LocalRfc3161TSA(root)
            data = b"duplicate CRL serial with removeFromCRL must fail closed"
            response = tsa.issue(data)
            now = datetime.now(timezone.utc)
            tsa_certificate = x509.load_pem_x509_certificate(
                tsa.tsa_cert.read_bytes()
            )
            ca_certificate = x509.load_pem_x509_certificate(
                tsa.ca_cert.read_bytes()
            )
            ca_private_key = serialization.load_pem_private_key(
                tsa.ca_key.read_bytes(), password=None
            )
            serial = tsa_certificate.serial_number
            remove_from_crl = (
                x509.RevokedCertificateBuilder()
                .serial_number(serial)
                .revocation_date(now - timedelta(minutes=3))
                .add_extension(
                    x509.CRLReason(x509.ReasonFlags.remove_from_crl),
                    critical=False,
                )
                .build()
            )
            key_compromise = (
                x509.RevokedCertificateBuilder()
                .serial_number(serial)
                .revocation_date(now - timedelta(minutes=2))
                .add_extension(
                    x509.CRLReason(x509.ReasonFlags.key_compromise),
                    critical=False,
                )
                .build()
            )
            crl = (
                x509.CertificateRevocationListBuilder()
                .issuer_name(ca_certificate.subject)
                .last_update(now - timedelta(minutes=5))
                .next_update(now + timedelta(days=2))
                .add_extension(
                    x509.AuthorityKeyIdentifier.from_issuer_public_key(
                        ca_certificate.public_key()
                    ),
                    critical=False,
                )
                .add_extension(x509.CRLNumber(3001), critical=False)
                .add_revoked_certificate(remove_from_crl)
                .add_revoked_certificate(key_compromise)
                .sign(private_key=ca_private_key, algorithm=hashes.SHA256())
            )
            historical_crl = root / "historical-duplicate-serial.crl"
            current_crl = root / "current-duplicate-serial.crl"
            encoded_crl = crl.public_bytes(serialization.Encoding.PEM)
            historical_crl.write_bytes(encoded_crl)
            current_crl.write_bytes(encoded_crl)

            real_run = trust_registry_history._run_bounded_process
            openssl_verify_calls: list[list[str]] = []

            def capture_verify_calls(command, *args, **kwargs):
                if command[:2] == ["openssl", "verify"] and "-CRLfile" in command:
                    openssl_verify_calls.append(command)
                return real_run(command, *args, **kwargs)

            with patch(
                "trust_registry_history._run_bounded_process",
                side_effect=capture_verify_calls,
            ):
                with self.assertRaisesRegex(
                    RegistryHistoryError,
                    "historical_tsa_crl_remove_from_crl_in_complete_crl",
                ):
                    verify_rfc3161_timestamp(
                        data,
                        response,
                        tsa.ca_cert,
                        historical_tsa_crl_file=historical_crl,
                        current_tsa_crl_file=current_crl,
                        require_tsa_revocation=True,
                        now=now,
                    )

            self.assertEqual(
                openssl_verify_calls,
                [],
                "the invalid complete CRL must be rejected before OpenSSL path verification",
            )

    def test_rfc3161_rejects_unknown_critical_crl_extension(self) -> None:
        self._assert_unknown_critical_crl_rejected(entry_extension=False)

    def test_rfc3161_rejects_unknown_critical_crl_entry_extension(self) -> None:
        self._assert_unknown_critical_crl_rejected(entry_extension=True)

    def _write_crl_without_next_update(
        self, tsa: LocalRfc3161TSA, destination: Path
    ) -> Path:
        """Create a correctly signed CRL with its optional nextUpdate omitted."""
        now = datetime.now(timezone.utc)
        ca_certificate = x509.load_pem_x509_certificate(tsa.ca_cert.read_bytes())
        ca_private_key = serialization.load_pem_private_key(
            tsa.ca_key.read_bytes(), password=None
        )
        crl = (
            x509.CertificateRevocationListBuilder()
            .issuer_name(ca_certificate.subject)
            .last_update(now - timedelta(minutes=5))
            .next_update(now + timedelta(days=2))
            .add_extension(
                x509.AuthorityKeyIdentifier.from_issuer_public_key(
                    ca_certificate.public_key()
                ),
                critical=False,
            )
            .add_extension(x509.CRLNumber(2001), critical=False)
            .sign(private_key=ca_private_key, algorithm=hashes.SHA256())
        )
        der = crl.public_bytes(serialization.Encoding.DER)

        def read_tlv(data: bytes, offset: int) -> tuple[int, int, int]:
            if offset < 0 or offset + 2 > len(data):
                raise AssertionError("truncated generated CRL DER")
            tag = data[offset]
            cursor = offset + 1
            first_length = data[cursor]
            cursor += 1
            if first_length < 0x80:
                length = first_length
            else:
                length_octets = first_length & 0x7F
                if length_octets == 0 or cursor + length_octets > len(data):
                    raise AssertionError("invalid generated CRL DER length")
                length = int.from_bytes(data[cursor:cursor + length_octets], "big")
                cursor += length_octets
            end = cursor + length
            if end > len(data):
                raise AssertionError("truncated generated CRL DER value")
            return tag, cursor, end

        def encode_tlv(tag: int, content: bytes) -> bytes:
            length = len(content)
            if length < 0x80:
                encoded_length = bytes((length,))
            else:
                length_bytes = length.to_bytes((length.bit_length() + 7) // 8, "big")
                encoded_length = bytes((0x80 | len(length_bytes),)) + length_bytes
            return bytes((tag,)) + encoded_length + content

        outer_tag, outer_start, outer_end = read_tlv(der, 0)
        self.assertEqual((outer_tag, outer_end), (0x30, len(der)))
        tbs_tag, tbs_start, tbs_end = read_tlv(der, outer_start)
        algorithm_tag, _, algorithm_end = read_tlv(der, tbs_end)
        self.assertEqual(tbs_tag, 0x30)
        self.assertEqual(algorithm_tag, 0x30)

        fields = []
        cursor = tbs_start
        while cursor < tbs_end:
            _, _, field_end = read_tlv(der, cursor)
            fields.append(der[cursor:field_end])
            cursor = field_end
        self.assertGreaterEqual(len(fields), 6)
        self.assertIn(fields[4][0], (0x17, 0x18), "nextUpdate must be the optional fifth field")
        # TBSCertList.nextUpdate is optional. Remove only that field and re-sign
        # the exact modified TBSCertList so the verifier receives a valid CRL.
        tbs_without_next_update = encode_tlv(0x30, b"".join(fields[:4] + fields[5:]))
        signature = ca_private_key.sign(
            tbs_without_next_update, padding.PKCS1v15(), hashes.SHA256()
        )
        algorithm_identifier = der[tbs_end:algorithm_end]
        unsigned_bit_string = encode_tlv(0x03, b"\x00" + signature)
        crl_without_next_update = encode_tlv(
            0x30, tbs_without_next_update + algorithm_identifier + unsigned_bit_string
        )
        encoded = base64.b64encode(crl_without_next_update).decode("ascii")
        pem_lines = [encoded[index:index + 64] for index in range(0, len(encoded), 64)]
        destination.write_text(
            "-----BEGIN X509 CRL-----\n"
            + "\n".join(pem_lines)
            + "\n-----END X509 CRL-----\n",
            encoding="ascii",
        )
        return destination

    def event(self, event_id, action, key_id="signing-key-2026", **extra):
        return {
            "event_id": event_id,
            "action": action,
            "key_id": key_id,
            "effective_at": "2026-06-01T12:00:00Z",
            "registry_sha256": "a" * 64,
            **extra,
        }

    def test_der_oid_decoder_accepts_valid_arcs_and_rejects_malformed_content(self) -> None:
        valid_cases = (
            (b"\x27", "0.39"),
            (b"\x2f", "1.7"),
            (b"\x55", "2.5"),
            (b"\x88\x37\x03", "2.999.3"),
            (b"\x2a\x81\x00", "1.2.128"),
        )
        for encoded, expected in valid_cases:
            with self.subTest(encoded=encoded):
                self.assertEqual(_decode_der_oid(encoded, 0, len(encoded)), expected)

        invalid_cases = (
            (b"", "empty OBJECT IDENTIFIER"),
            (b"\x80\x00", "non-minimal OBJECT IDENTIFIER arc"),
            (b"\x2a\x86", "truncated OBJECT IDENTIFIER arc"),
        )
        for encoded, message in invalid_cases:
            with self.subTest(encoded=encoded):
                with self.assertRaisesRegex(ValueError, message):
                    _decode_der_oid(encoded, 0, len(encoded))

    def test_der_oid_decoder_bounds_total_content_and_individual_arcs(self) -> None:
        max_content = trust_registry_history.MAX_DER_OID_CONTENT_BYTES
        max_arc = trust_registry_history.MAX_DER_OID_ARC_BYTES

        # Exact configured limits remain accepted.
        accepted_content = b"\x2a" + (b"\x01" * (max_content - 1))
        self.assertTrue(
            _decode_der_oid(accepted_content, 0, len(accepted_content)).startswith("1.2.")
        )
        accepted_arc = b"\x2a" + (b"\x81" * (max_arc - 1)) + b"\x01"
        self.assertTrue(
            _decode_der_oid(accepted_arc, 0, len(accepted_arc)).startswith("1.2.")
        )

        oversized_content = b"\x2a" + (b"\x01" * max_content)
        with self.assertRaisesRegex(ValueError, "OBJECT IDENTIFIER exceeds size limit"):
            _decode_der_oid(oversized_content, 0, len(oversized_content))

        oversized_arc = b"\x2a" + (b"\x81" * max_arc) + b"\x01"
        with self.assertRaisesRegex(ValueError, "OBJECT IDENTIFIER arc exceeds size limit"):
            _decode_der_oid(oversized_arc, 0, len(oversized_arc))

    def test_crl_signature_algorithm_identifiers_accept_matching_der(self) -> None:
        def tlv(tag: int, content: bytes) -> bytes:
            length = len(content)
            if length < 128:
                encoded_length = bytes((length,))
            else:
                length_bytes = length.to_bytes((length.bit_length() + 7) // 8, "big")
                encoded_length = bytes((0x80 | len(length_bytes),)) + length_bytes
            return bytes((tag,)) + encoded_length + content

        algorithm = tlv(
            0x30,
            bytes.fromhex("06092a864886f70d01010b") + bytes.fromhex("0500"),
        )
        tbs = tlv(0x30, bytes.fromhex("020101") + algorithm)
        der = tlv(0x30, tbs + algorithm + tlv(0x03, b"\x00\x00"))
        _validate_crl_signature_algorithm_identifiers(der, "test")

    def test_crl_signature_algorithm_identifiers_reject_mismatch(self) -> None:
        def tlv(tag: int, content: bytes) -> bytes:
            length = len(content)
            if length < 128:
                encoded_length = bytes((length,))
            else:
                length_bytes = length.to_bytes((length.bit_length() + 7) // 8, "big")
                encoded_length = bytes((0x80 | len(length_bytes),)) + length_bytes
            return bytes((tag,)) + encoded_length + content

        inner = tlv(
            0x30,
            bytes.fromhex("06092a864886f70d010104") + bytes.fromhex("0500"),
        )
        outer = tlv(
            0x30,
            bytes.fromhex("06092a864886f70d01010b") + bytes.fromhex("0500"),
        )
        tbs = tlv(0x30, bytes.fromhex("020101") + inner)
        der = tlv(0x30, tbs + outer + tlv(0x03, b"\x00\x00"))
        with self.assertRaisesRegex(
            RegistryHistoryError, "test_crl_signature_algorithm_mismatch"
        ):
            _validate_crl_signature_algorithm_identifiers(der, "test")

    def test_crl_signature_algorithm_identifiers_rejects_sha1_and_md5(self) -> None:
        def tlv(tag: int, content: bytes) -> bytes:
            length = len(content)
            if length < 128:
                encoded_length = bytes((length,))
            else:
                length_bytes = length.to_bytes((length.bit_length() + 7) // 8, "big")
                encoded_length = bytes((0x80 | len(length_bytes),)) + length_bytes
            return bytes((tag,)) + encoded_length + content

        for algorithm_oid in (
            "06092a864886f70d010105",  # sha1WithRSAEncryption
            "06092a864886f70d010104",  # md5WithRSAEncryption
            "06072a8648ce3d0401",      # ecdsa-with-SHA1
            "06072a8648ce380403",      # dsa-with-sha1
        ):
            with self.subTest(algorithm_oid=algorithm_oid):
                algorithm = tlv(0x30, bytes.fromhex(algorithm_oid) + bytes.fromhex("0500"))
                tbs = tlv(0x30, bytes.fromhex("020101") + algorithm)
                der = tlv(0x30, tbs + algorithm + tlv(0x03, b"\x00\x00"))
                with self.assertRaisesRegex(
                    RegistryHistoryError, "test_crl_signature_algorithm_weak"
                ):
                    _validate_crl_signature_algorithm_identifiers(der, "test")

    def test_crl_signature_algorithm_identifiers_rejects_pss_sha1_default(self) -> None:
        def tlv(tag: int, content: bytes) -> bytes:
            length = len(content)
            if length < 128:
                encoded_length = bytes((length,))
            else:
                length_bytes = length.to_bytes((length.bit_length() + 7) // 8, "big")
                encoded_length = bytes((0x80 | len(length_bytes),)) + length_bytes
            return bytes((tag,)) + encoded_length + content

        algorithm = tlv(0x30, bytes.fromhex("06092a864886f70d01010a"))
        tbs = tlv(0x30, bytes.fromhex("020101") + algorithm)
        der = tlv(0x30, tbs + algorithm + tlv(0x03, b"\x00\x00"))
        with self.assertRaisesRegex(
            RegistryHistoryError, "test_crl_signature_algorithm_weak"
        ):
            _validate_crl_signature_algorithm_identifiers(der, "test")

    def test_crl_signature_algorithm_identifiers_rejects_pss_md5_and_sha1(self) -> None:
        def tlv(tag: int, content: bytes) -> bytes:
            length = len(content)
            if length < 128:
                encoded_length = bytes((length,))
            else:
                length_bytes = length.to_bytes((length.bit_length() + 7) // 8, "big")
                encoded_length = bytes((0x80 | len(length_bytes),)) + length_bytes
            return bytes((tag,)) + encoded_length + content

        for hash_oid in (
            "06082a864886f70d0205",  # id-md5
            "06052b0e03021a",        # id-sha1
        ):
            with self.subTest(hash_oid=hash_oid):
                hash_algorithm = tlv(
                    0x30, bytes.fromhex(hash_oid) + bytes.fromhex("0500")
                )
                hash_field = tlv(0xA0, hash_algorithm)
                params = tlv(0x30, hash_field)
                algorithm = tlv(
                    0x30, bytes.fromhex("06092a864886f70d01010a") + params
                )
                tbs = tlv(0x30, bytes.fromhex("020101") + algorithm)
                der = tlv(0x30, tbs + algorithm + tlv(0x03, b"\x00\x00"))
                with self.assertRaisesRegex(
                    RegistryHistoryError, "test_crl_signature_algorithm_weak"
                ):
                    _validate_crl_signature_algorithm_identifiers(der, "test")

    def test_crl_signature_algorithm_identifiers_rejects_pss_mgf1_sha1_default(self) -> None:
        def tlv(tag: int, content: bytes) -> bytes:
            length = len(content)
            if length < 128:
                encoded_length = bytes((length,))
            else:
                length_bytes = length.to_bytes((length.bit_length() + 7) // 8, "big")
                encoded_length = bytes((0x80 | len(length_bytes),)) + length_bytes
            return bytes((tag,)) + encoded_length + content

        sha256 = tlv(
            0x30, bytes.fromhex("0609608648016503040201") + bytes.fromhex("0500")
        )
        params = tlv(0x30, tlv(0xA0, sha256))
        algorithm = tlv(0x30, bytes.fromhex("06092a864886f70d01010a") + params)
        tbs = tlv(0x30, bytes.fromhex("020101") + algorithm)
        der = tlv(0x30, tbs + algorithm + tlv(0x03, b"\x00\x00"))
        with self.assertRaisesRegex(
            RegistryHistoryError, "test_crl_signature_algorithm_weak"
        ):
            _validate_crl_signature_algorithm_identifiers(der, "test")

    def test_crl_signature_algorithm_identifiers_rejects_pss_weak_mgf1_digest(self) -> None:
        def tlv(tag: int, content: bytes) -> bytes:
            length = len(content)
            if length < 128:
                encoded_length = bytes((length,))
            else:
                length_bytes = length.to_bytes((length.bit_length() + 7) // 8, "big")
                encoded_length = bytes((0x80 | len(length_bytes),)) + length_bytes
            return bytes((tag,)) + encoded_length + content

        sha256 = tlv(
            0x30, bytes.fromhex("0609608648016503040201") + bytes.fromhex("0500")
        )
        for weak_hash_oid in (
            "06082a864886f70d0205",  # MD5
            "06052b0e03021a",        # SHA-1
        ):
            with self.subTest(weak_hash_oid=weak_hash_oid):
                weak_hash = tlv(
                    0x30, bytes.fromhex(weak_hash_oid) + bytes.fromhex("0500")
                )
                mgf1 = tlv(
                    0x30,
                    bytes.fromhex("06092a864886f70d010108") + weak_hash,
                )
                params = tlv(0x30, tlv(0xA0, sha256) + tlv(0xA1, mgf1))
                algorithm = tlv(
                    0x30, bytes.fromhex("06092a864886f70d01010a") + params
                )
                tbs = tlv(0x30, bytes.fromhex("020101") + algorithm)
                der = tlv(0x30, tbs + algorithm + tlv(0x03, b"\x00\x00"))
                with self.assertRaisesRegex(
                    RegistryHistoryError, "test_crl_signature_algorithm_weak"
                ):
                    _validate_crl_signature_algorithm_identifiers(der, "test")

    def test_crl_signature_algorithm_identifiers_rejects_nonminimal_oid(self) -> None:
        # Valid enclosing lengths, but the OID contains a non-minimal arc.
        oid = bytes.fromhex("060a802b06010401d679020402")
        algorithm = bytes((0x30, len(oid) + 2)) + oid + bytes.fromhex("0500")
        tbs = bytes((0x30, 3 + len(algorithm))) + bytes.fromhex("020101") + algorithm
        content = tbs + algorithm + bytes.fromhex("03020000")
        der = bytes((0x30, len(content))) + content
        with self.assertRaisesRegex(
            RegistryHistoryError, "test_crl_signature_algorithm_invalid"
        ):
            _validate_crl_signature_algorithm_identifiers(der, "test")

    def test_crl_signature_algorithm_identifiers_accepts_pss_sha256(self) -> None:
        def tlv(tag: int, content: bytes) -> bytes:
            length = len(content)
            if length < 128:
                encoded_length = bytes((length,))
            else:
                length_bytes = length.to_bytes((length.bit_length() + 7) // 8, "big")
                encoded_length = bytes((0x80 | len(length_bytes),)) + length_bytes
            return bytes((tag,)) + encoded_length + content

        hash_algorithm = tlv(
            0x30, bytes.fromhex("0609608648016503040201") + bytes.fromhex("0500")
        )
        mgf1_hash = tlv(
            0x30, bytes.fromhex("0609608648016503040201") + bytes.fromhex("0500")
        )
        mgf1 = tlv(
            0x30, bytes.fromhex("06092a864886f70d010108") + mgf1_hash
        )
        params = tlv(0x30, tlv(0xA0, hash_algorithm) + tlv(0xA1, mgf1))
        algorithm = tlv(0x30, bytes.fromhex("06092a864886f70d01010a") + params)
        tbs = tlv(0x30, bytes.fromhex("020101") + algorithm)
        der = tlv(0x30, tbs + algorithm + tlv(0x03, b"\x00\x00"))
        _validate_crl_signature_algorithm_identifiers(der, "test")

    def test_crl_signature_algorithm_identifiers_rejects_primitive_pss_salt_and_trailer_tags(self) -> None:
        def tlv(tag: int, content: bytes) -> bytes:
            return bytes((tag, len(content))) + content

        sha256 = tlv(
            0x30, bytes.fromhex("0609608648016503040201") + bytes.fromhex("0500")
        )
        mgf1 = tlv(0x30, bytes.fromhex("06092a864886f70d010108") + sha256)
        for field in (tlv(0x82, b"\x1e"), tlv(0x83, b"\x02")):
            with self.subTest(field=field.hex()):
                params = tlv(0x30, tlv(0xA0, sha256) + tlv(0xA1, mgf1) + field)
                algorithm = tlv(0x30, bytes.fromhex("06092a864886f70d01010a") + params)
                tbs = tlv(0x30, bytes.fromhex("020101") + algorithm)
                der = tlv(0x30, tbs + algorithm + tlv(0x03, b"\x00\x00"))
                with self.assertRaisesRegex(
                    RegistryHistoryError, "test_crl_signature_algorithm_invalid"
                ):
                    _validate_crl_signature_algorithm_identifiers(der, "test")

    def test_crl_signature_algorithm_identifiers_rejects_invalid_pss_salt_and_trailer(self) -> None:
        def tlv(tag: int, content: bytes) -> bytes:
            length = len(content)
            if length < 128:
                encoded_length = bytes((length,))
            else:
                length_bytes = length.to_bytes((length.bit_length() + 7) // 8, "big")
                encoded_length = bytes((0x80 | len(length_bytes),)) + length_bytes
            return bytes((tag,)) + encoded_length + content

        sha256 = tlv(
            0x30, bytes.fromhex("0609608648016503040201") + bytes.fromhex("0500")
        )
        mgf1 = tlv(
            0x30,
            bytes.fromhex("06092a864886f70d010108") + sha256,
        )
        for field in (
            tlv(0xA2, tlv(0x02, b"\x80")),
            tlv(0xA2, tlv(0x02, b"\x00\x14")),
            tlv(0xA3, tlv(0x02, b"\x01")),
            tlv(0xA3, tlv(0x02, b"\x02")),
        ):
            with self.subTest(field=field.hex()):
                params = tlv(0x30, tlv(0xA0, sha256) + tlv(0xA1, mgf1) + field)
                algorithm = tlv(0x30, bytes.fromhex("06092a864886f70d01010a") + params)
                tbs = tlv(0x30, bytes.fromhex("020101") + algorithm)
                der = tlv(0x30, tbs + algorithm + tlv(0x03, b"\x00\x00"))
                with self.assertRaisesRegex(
                    RegistryHistoryError, "test_crl_signature_algorithm_invalid"
                ):
                    _validate_crl_signature_algorithm_identifiers(der, "test")

    def test_crl_signature_algorithm_identifiers_accepts_pss_nondefault_salt(self) -> None:
        def tlv(tag: int, content: bytes) -> bytes:
            length = len(content)
            if length < 128:
                encoded_length = bytes((length,))
            else:
                length_bytes = length.to_bytes((length.bit_length() + 7) // 8, "big")
                encoded_length = bytes((0x80 | len(length_bytes),)) + length_bytes
            return bytes((tag,)) + encoded_length + content

        sha256 = tlv(
            0x30, bytes.fromhex("0609608648016503040201") + bytes.fromhex("0500")
        )
        mgf1 = tlv(0x30, bytes.fromhex("06092a864886f70d010108") + sha256)
        params = tlv(0x30, tlv(0xA0, sha256) + tlv(0xA1, mgf1) + tlv(0xA2, tlv(0x02, b"\x1e")))
        algorithm = tlv(0x30, bytes.fromhex("06092a864886f70d01010a") + params)
        tbs = tlv(0x30, bytes.fromhex("020101") + algorithm)
        der = tlv(0x30, tbs + algorithm + tlv(0x03, b"\x00\x00"))
        _validate_crl_signature_algorithm_identifiers(der, "test")

    def test_crl_signature_algorithm_identifiers_reject_malformed_der(self) -> None:
        with self.assertRaisesRegex(
            RegistryHistoryError, "test_crl_signature_algorithm_invalid"
        ):
            _validate_crl_signature_algorithm_identifiers(b"\x30\x80", "test")

    def test_der_tlv_rejects_malformed_length_and_tag_boundaries(self) -> None:
        cases = (
            (b"\x1f\x01\x00", "high-tag-number DER form is unsupported"),
            (b"\x04\x80", "invalid DER length"),
            (b"\x04\x85\x01\x00\x00\x00\x00", "invalid DER length"),
            (b"\x04\x82\x01", "invalid DER length"),
            (b"\x04\x82\x00\x80" + b"\x00" * 128, "invalid DER length"),
            (b"\x04\x81\x7f" + b"\x00" * 127, "non-minimal DER length"),
            (b"\x04\x03ab", "truncated DER value"),
            (b"", "truncated DER tag or length"),
        )
        for encoded, expected_error in cases:
            with self.subTest(encoded=encoded[:8]):
                with self.assertRaisesRegex(ValueError, expected_error):
                    _read_der_tlv(encoded, 0)

    def test_crl_required_extensions_reject_v1_crl_with_extensions(self) -> None:
        text = (
            "        Version 1 (0x0)\n"
            "        X509v3 Authority Key Identifier:\n"
            "            01:23:45:67\n"
            "        X509v3 CRL Number:\n"
            "            1\n"
        )
        with self.assertRaisesRegex(
            RegistryHistoryError, "test_crl_version_invalid"
        ):
            _validate_crl_required_extensions(text, "test")

    def test_crl_required_extensions_reject_missing_crl_version(self) -> None:
        text = (
            "        X509v3 Authority Key Identifier:\n"
            "            01:23:45:67\n"
            "        X509v3 CRL Number:\n"
            "            1\n"
        )
        with self.assertRaisesRegex(
            RegistryHistoryError, "test_crl_version_invalid"
        ):
            _validate_crl_required_extensions(text, "test")

    def test_crl_required_extensions_accept_valid_aki_and_number(self) -> None:
        # OpenSSL prints CRL AKI as raw colon-separated octets.
        text = (
            "        X509v3 Authority Key Identifier: \n"
            "            01:23:45:67:89:AB:CD:EF\n"
            "        X509v3 CRL Number: \n"
            "            4096\n"
        )
        self._validate_test_crl_extensions(text)

        # Also accept the explicit keyid: prefix used by some OpenSSL outputs.
        prefixed = text.replace(
            "            01:23:45:67:89:AB:CD:EF\n",
            "            keyid:01:23:45:67:89:AB:CD:EF\n",
        )
        self._validate_test_crl_extensions(prefixed)

    def test_crl_required_extensions_reject_duplicate_extensions(self) -> None:
        text = (
            "        X509v3 Authority Key Identifier:\n"
            "            keyid:01:02\n"
            "        X509v3 Authority Key Identifier:\n"
            "            keyid:03:04\n"
            "        X509v3 CRL Number:\n"
            "            1\n"
        )
        with self.assertRaisesRegex(
            RegistryHistoryError,
            "test_crl_authority_key_identifier_missing_or_duplicated",
        ):
            self._validate_test_crl_extensions(text)

        text = (
            "        X509v3 Authority Key Identifier:\n"
            "            keyid:01:02\n"
            "        X509v3 CRL Number:\n"
            "            1\n"
            "        X509v3 CRL Number:\n"
            "            2\n"
        )
        with self.assertRaisesRegex(
            RegistryHistoryError, "test_crl_number_missing_or_duplicated"
        ):
            self._validate_test_crl_extensions(text)

    def test_crl_required_extensions_reject_missing_aki(self) -> None:
        text = "        X509v3 CRL Number:\n            1\n"
        with self.assertRaisesRegex(
            RegistryHistoryError, "test_crl_authority_key_identifier_missing_or_duplicated"
        ):
            self._validate_test_crl_extensions(text)

    def test_crl_required_extensions_reject_missing_crl_number(self) -> None:
        text = "        X509v3 Authority Key Identifier:\n            keyid:01:02\n"
        with self.assertRaisesRegex(
            RegistryHistoryError, "test_crl_number_missing_or_duplicated"
        ):
            self._validate_test_crl_extensions(text)

    def test_crl_required_extensions_reject_delta_crl(self) -> None:
        text = (
            "        X509v3 Delta CRL Indicator: critical\n"
            "            Base CRL: 1\n"
            "        X509v3 Authority Key Identifier:\n"
            "            01:02\n"
            "        X509v3 CRL Number:\n"
            "            2\n"
        )
        with self.assertRaisesRegex(
            RegistryHistoryError, "test_delta_crl_unsupported"
        ):
            self._validate_test_crl_extensions(text)

    def test_crl_required_extensions_reject_issuing_distribution_point(self) -> None:
        # Any IDP extension can scope a CRL; this verifier requires complete
        # issuer-wide coverage and therefore rejects every IDP form.
        idp_bodies = (
            "            Indirect CRL\n",
            "            Only Some Reasons:\n                Key Compromise\n",
            "            Only Contains User Certificates\n",
            "            Only Contains CA Certificates\n",
            "            Only Contains Attribute Certificates\n",
            "            Full Name:\n                URI:http://example.test/crl\n",
            "",
        )
        for body in idp_bodies:
            with self.subTest(body=body):
                text = (
                    "        X509v3 Issuing Distribution Point: critical\n"
                    + body
                    + "        X509v3 Authority Key Identifier:\n"
                    "            01:02\n"
                    "        X509v3 CRL Number:\n"
                    "            2\n"                )
                with self.assertRaisesRegex(
                    RegistryHistoryError,
                    "test_crl_issuing_distribution_point_unsupported",
                ):
                    self._validate_test_crl_extensions(text)

    def test_crl_required_extensions_reject_duplicate_issuing_distribution_point(self) -> None:
        text = (
            "        X509v3 Issuing Distribution Point: critical\n"
            "        X509v3 Issuing Distribution Point: critical\n"
            "        X509v3 Authority Key Identifier:\n"
            "            01:02\n"
            "        X509v3 CRL Number:\n"
            "            2\n"
        )
        with self.assertRaisesRegex(
            RegistryHistoryError,
            "test_crl_issuing_distribution_point_duplicated",
        ):
            self._validate_test_crl_extensions(text)

    def test_crl_required_extensions_reject_remove_from_crl_in_complete_crl(self) -> None:
        for reason_text in (
            "                X509v3 CRL Reason Code:\n"
            "                    Remove From CRL\n",
            "                X509v3 CRL Reason Code: Remove From CRL\n",
        ):
            with self.subTest(reason_text=reason_text):
                text = (
                    "        Revoked Certificates:\n"
                    "            Serial Number: 01\n"
                    + reason_text
                    + "        X509v3 Authority Key Identifier:\n"
                    "            01:02\n"
                    "        X509v3 CRL Number:\n"
                    "            1\n"
                )
                with self.assertRaisesRegex(
                    RegistryHistoryError,
                    "test_crl_remove_from_crl_in_complete_crl",
                ):
                    self._validate_test_crl_extensions(text)

    def test_crl_required_extensions_reject_certificate_issuer_entry_extension(self) -> None:
        # certificateIssuer is restricted to indirect CRLs. OpenSSL 3.5.5
        # accepts a direct CRL carrying this extension and can ignore the
        # revoked entry, so reject it before invoking openssl verify.
        text = (
            "        Revoked Certificates:\n"
            "            Serial Number: 2A\n"
            "            CRL entry extensions:\n"
            "                X509v3 Certificate Issuer: critical\n"
            "                    DirName:/CN=Different CA\n"
            "        X509v3 Authority Key Identifier:\n"
            "            01:02\n"
            "        X509v3 CRL Number:\n"
            "            1\n"
        )
        with self.assertRaisesRegex(
            RegistryHistoryError, "test_crl_certificate_issuer_unsupported"
        ):
            self._validate_test_crl_extensions(text)

    def test_crl_required_extensions_reject_critical_extensions(self) -> None:
        text = (
            "        X509v3 Authority Key Identifier: critical\n"
            "            keyid:01:02\n"
            "        X509v3 CRL Number:\n"
            "            1\n"
        )
        with self.assertRaisesRegex(
            RegistryHistoryError, "test_crl_required_extension_critical"
        ):
            self._validate_test_crl_extensions(text)

    def test_crl_required_extensions_reject_malformed_aki(self) -> None:
        text = (
            "        X509v3 Authority Key Identifier:\n"
            "            keyid:GG:02\n"
            "        X509v3 CRL Number:\n"
            "            1\n"
        )
        with self.assertRaisesRegex(
            RegistryHistoryError, "test_crl_authority_key_identifier_invalid"
        ):
            self._validate_test_crl_extensions(text)

    def test_crl_required_extensions_reject_negative_or_malformed_number(self) -> None:
        for value in ("-1", "01", "not-a-number"):
            with self.subTest(value=value):
                text = (
                    "        X509v3 Authority Key Identifier:\n"
                    "            keyid:01:02\n"
                    "        X509v3 CRL Number:\n"
                    f"            {value}\n"
                )
                with self.assertRaisesRegex(
                    RegistryHistoryError, "test_crl_number_invalid"
                ):
                    self._validate_test_crl_extensions(text)

    def test_crl_required_extensions_accept_maximum_20_octet_number(self) -> None:
        text = (
            "        X509v3 Authority Key Identifier:\n"
            "            keyid:01:02\n"
            "        X509v3 CRL Number:\n"
            f"            {2**159 - 1}\n"
        )
        self._validate_test_crl_extensions(text)

    def test_crl_required_extensions_accept_openssl_hex_number(self) -> None:
        # OpenSSL prints large ASN.1 INTEGER values in hexadecimal notation.
        text = (
            "        X509v3 Authority Key Identifier:\n"
            "            keyid:01:02\n"
            "        X509v3 CRL Number: \n"
            "            0x7FFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFF\n"
        )
        self._validate_test_crl_extensions(text)

    def test_crl_required_extensions_reject_hex_number_over_20_octets(self) -> None:
        text = (
            "        X509v3 Authority Key Identifier:\n"
            "            keyid:01:02\n"
            "        X509v3 CRL Number: \n"
            "            0x8000000000000000000000000000000000000000\n"
        )
        with self.assertRaisesRegex(
            RegistryHistoryError, "test_crl_number_invalid"
        ):
            self._validate_test_crl_extensions(text)

    def test_crl_required_extensions_reject_number_over_20_octets(self) -> None:
        text = (
            "        X509v3 Authority Key Identifier:\n"
            "            keyid:01:02\n"
            "        X509v3 CRL Number:\n"
            f"            {2**159}\n"
        )
        with self.assertRaisesRegex(
            RegistryHistoryError, "test_crl_number_invalid"
        ):
            self._validate_test_crl_extensions(text)


    def test_crl_required_extensions_accept_aki_with_issuer_and_serial(self) -> None:
        text = (
            "        X509v3 Authority Key Identifier:\n"
            "            keyid:01:02:03\n"
            "            DirName:/CN=AKI Test CA\n"
            "            serial:2A\n"
            "        X509v3 CRL Number:\n"
            "            1\n"
        )
        self._validate_test_crl_extensions(text)

    def test_crl_required_extensions_reject_aki_without_key_identifier(self) -> None:
        # RFC 5280 CRL profile requires the key-identifier method; issuer and
        # serial fields alone are not sufficient for a conforming CRL.
        text = (
            "        X509v3 Authority Key Identifier:\n"
            "            DirName:/CN=AKI Test CA\n"
            "            serial:2A\n"
            "        X509v3 CRL Number:\n"
            "            1\n"
        )
        with self.assertRaisesRegex(
            RegistryHistoryError, "test_crl_authority_key_identifier_invalid"
        ):
            self._validate_test_crl_extensions(text)

    def test_crl_required_extensions_reject_unpaired_aki_issuer_and_serial(self) -> None:
        cases = {
            "issuer_without_serial": (
                "            keyid:01:02:03\n"
                "            DirName:/CN=AKI Test CA\n"
            ),
            "serial_without_issuer": (
                "            keyid:01:02:03\n"
                "            serial:2A\n"
            ),
        }
        for name, aki_body in cases.items():
            with self.subTest(name=name):
                text = (
                    "        X509v3 Authority Key Identifier:\n"
                    + aki_body
                    + "        X509v3 CRL Number:\n"
                    "            1\n"
                )
                with self.assertRaisesRegex(
                    RegistryHistoryError,
                    "test_crl_authority_key_identifier_invalid",
                ):
                    self._validate_test_crl_extensions(text)


    def test_crl_required_extensions_recognizes_supported_aki_issuer_general_names(
        self,
    ) -> None:
        # These labels match OpenSSL 3.5.5 output from correctly signed CRLs.
        # X400Address and EDIPartyName were DER-encoded directly because
        # cryptography's public X.509 API does not expose those GeneralName types.
        issuer_names = (
            "DirName:/CN=AKI Test CA",
            "DNS:ca.example.test",
            "email:ca@example.test",
            "URI:https://ca.example.test/crl",
            "IP Address:192.0.2.9",
            "Registered ID:1.2.3.4.5",
            "othername: 1.2.3.4.6:foo",
            "X400Name:<unsupported>",
            "EdiPartyName:<unsupported>",
        )
        for issuer_name in issuer_names:
            with self.subTest(issuer_name=issuer_name):
                paired = (
                    "        X509v3 Authority Key Identifier:\n"
                    "            keyid:01:02:03\n"
                    f"            {issuer_name}\n"
                    "            serial:2A\n"
                    "        X509v3 CRL Number:\n"
                    "            1\n"
                )
                self._validate_test_crl_extensions(paired)

                unpaired = (
                    "        X509v3 Authority Key Identifier:\n"
                    "            keyid:01:02:03\n"
                    f"            {issuer_name}\n"
                    "        X509v3 CRL Number:\n"
                    "            1\n"
                )
                with self.assertRaisesRegex(
                    RegistryHistoryError,
                    "test_crl_authority_key_identifier_invalid",
                ):
                    self._validate_test_crl_extensions(unpaired)


    def test_bounded_file_reader_rejects_oversized_temporary_output(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "oversized.pem"
            path.write_bytes(b"x" * 9)
            with self.assertRaisesRegex(
                RegistryHistoryError, "test_output_too_large_or_unsafe"
            ):
                _read_bounded_file(path, 8, "test_output_too_large_or_unsafe")

    def test_bounded_process_accepts_output_within_limit(self) -> None:
        result = _run_bounded_process(
            [sys.executable, "-c", "print('ok')"], timeout=5
        )
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "ok\n")

    def test_bounded_process_kills_child_on_output_limit(self) -> None:
        with self.assertRaisesRegex(
            RegistryHistoryError, "openssl_output_limit_exceeded"
        ):
            with patch("trust_registry_history.MAX_OPENSSL_OUTPUT_BYTES", 1024):
                _run_bounded_process(
                    [
                        sys.executable, "-c",
                        "import sys; sys.stdout.write('x' * 8192)",
                    ],
                    timeout=5,
                )

    def test_bounded_process_enforces_timeout(self) -> None:
        with self.assertRaises(subprocess.TimeoutExpired):
            _run_bounded_process(
                [sys.executable, "-c", "import time; time.sleep(2)"],
                timeout=0.05,
            )

    def test_pem_certificate_extractor_rejects_malformed_block_boundaries_and_base64(self) -> None:
        valid_body = base64.b64encode(b"synthetic-der").decode("ascii").encode("ascii")
        valid = b"-----BEGIN CERTIFICATE-----\n" + valid_body + b"\n-----END CERTIFICATE-----\n"
        self.assertEqual(_extract_pem_blocks(valid, "CERTIFICATE", "pem_invalid"), [valid.rstrip()])

        malformed_cases = (
            valid + b"\n-----BEGIN CERTIFICATE-----\n" + valid_body + b"\n",
            valid + b"\n-----END CERTIFICATE-----\n",
            valid + b"\n-----BEGIN CERTIFICATE-----\nnot-base64!\n-----END CERTIFICATE-----\n",
            valid + b"\n-----BEGIN CERTIFICATE-----\n-----END CERTIFICATE-----\n",
        )
        for payload in malformed_cases:
            with self.subTest(payload=payload[-80:]):
                with self.assertRaisesRegex(RegistryHistoryError, "pem_invalid"):
                    _extract_pem_blocks(payload, "CERTIFICATE", "pem_invalid")

    def test_pem_bundle_rejects_excessive_certificate_count(self) -> None:
        blocks = [b"certificate"] * 3
        self.assertEqual(_enforce_pem_block_limit(blocks, 3, "too_many"), blocks)
        with self.assertRaisesRegex(RegistryHistoryError, "too_many"):
            _enforce_pem_block_limit(blocks, 2, "too_many")

    def test_pem_bundle_rejects_excessive_crl_count(self) -> None:
        blocks = [b"crl"] * 2
        with self.assertRaisesRegex(RegistryHistoryError, "crl_count_limit_exceeded"):
            _enforce_pem_block_limit(blocks, 1, "crl_count_limit_exceeded")

    def chain(self):
        first = build_history_record(self.event("evt-1", "key_added"), 1)
        second = build_history_record(
            self.event("evt-2", "key_retired"), 2, first["event_sha256"]
        )
        records = [first, second]
        return records, build_history_checkpoint(records)


    def _signed_anchor(
        self, root: Path, anchored_at: str = "2026-11-28T12:00:00Z"
    ):
        private_key = root / "anchor-private.pem"
        public_key = root / "anchor-public.pem"
        subprocess.run(
            ["openssl", "genpkey", "-algorithm", "ED25519", "-out", str(private_key)],
            check=True, capture_output=True, timeout=15,
        )
        subprocess.run(
            ["openssl", "pkey", "-in", str(private_key), "-pubout", "-out", str(public_key)],
            check=True, capture_output=True, timeout=15,
        )
        records, checkpoint = self.chain()
        statement = build_history_anchor_statement(
            "security-key-lifecycle", checkpoint, anchored_at, "external-anchor-2026"
        )
        statement_path = root / "anchor.json"
        signature_path = root / "anchor.sig"
        from artifact_integrity import canonical_json_bytes
        statement_path.write_bytes(canonical_json_bytes(statement))
        subprocess.run(
            ["openssl", "pkeyutl", "-sign", "-inkey", str(private_key), "-rawin",
             "-in", str(statement_path), "-out", str(signature_path)],
            check=True, capture_output=True, timeout=15,
        )
        anchor = {
            **statement,
            "signature": base64.b64encode(signature_path.read_bytes()).decode("ascii"),
        }
        return records, anchor, public_key

    def test_signed_external_anchor_authenticates_history_checkpoint(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            records, anchor, public_key = self._signed_anchor(Path(temp_dir))
            report = verify_history_anchor(records, anchor, public_key, "external-anchor-2026", "security-key-lifecycle")
        self.assertEqual(report["status"], "signed_checkpoint_verified")
        self.assertEqual(report["history"]["event_count"], 2)
        self.assertEqual(report["log_id"], "security-key-lifecycle")

    def test_signed_external_anchor_rejects_tampered_history(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            records, anchor, public_key = self._signed_anchor(Path(temp_dir))
            changed = copy.deepcopy(records)
            changed[0]["event"]["event_id"] = "tampered-event-id"
            with self.assertRaisesRegex(RegistryHistoryError, "history_event_hash_mismatch"):
                verify_history_anchor(changed, anchor, public_key, "external-anchor-2026", "security-key-lifecycle")

    def test_signed_external_anchor_rejects_wrong_anchor_key_id(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            records, anchor, public_key = self._signed_anchor(Path(temp_dir))
            with self.assertRaisesRegex(RegistryHistoryError, "untrusted_history_anchor_key_id"):
                verify_history_anchor(records, anchor, public_key, "other-anchor", "security-key-lifecycle")


    def test_signed_external_anchor_rejects_wrong_log_id(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            records, anchor, public_key = self._signed_anchor(Path(temp_dir))
            with self.assertRaisesRegex(
                RegistryHistoryError, "untrusted_history_anchor_log_id"
            ):
                verify_history_anchor(
                    records, anchor, public_key, "external-anchor-2026",
                    "another-log",
                )

    def test_signed_anchor_from_another_valid_history_cannot_authenticate_this_chain(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            records, _, public_key = self._signed_anchor(root)

            # Create a different, internally valid history with the same log ID
            # and sign its checkpoint with the same trusted anchor key.
            foreign_first = build_history_record(
                self.event("foreign-evt-1", "key_added"), 1
            )
            foreign_second = build_history_record(
                self.event("foreign-evt-2", "key_retired"),
                2,
                foreign_first["event_sha256"],
            )
            foreign_records = [foreign_first, foreign_second]
            foreign_checkpoint = build_history_checkpoint(foreign_records)
            foreign_statement = build_history_anchor_statement(
                "security-key-lifecycle",
                foreign_checkpoint,
                "2026-11-28T12:00:00Z",
                "external-anchor-2026",
            )

            from artifact_integrity import canonical_json_bytes
            statement_path = root / "foreign-anchor.json"
            signature_path = root / "foreign-anchor.sig"
            statement_path.write_bytes(canonical_json_bytes(foreign_statement))
            subprocess.run(
                [
                    "openssl", "pkeyutl", "-sign", "-inkey",
                    str(root / "anchor-private.pem"), "-rawin",
                    "-in", str(statement_path), "-out", str(signature_path),
                ],
                check=True, capture_output=True, timeout=15,
            )
            foreign_anchor = {
                **foreign_statement,
                "signature": base64.b64encode(
                    signature_path.read_bytes()
                ).decode("ascii"),
            }

            # Prove this is not a bad-signature or wrong-log-ID case.
            with self.assertRaisesRegex(
                RegistryHistoryError, "history_head_checkpoint_mismatch"
            ):
                verify_history_anchor(
                    records,
                    foreign_anchor,
                    public_key,
                    "external-anchor-2026",
                    "security-key-lifecycle",
                )

    def test_signed_external_anchor_rejects_changed_checkpoint(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            records, anchor, public_key = self._signed_anchor(Path(temp_dir))
            changed = copy.deepcopy(anchor)
            changed["checkpoint"]["head_sha256"] = "f" * 64
            with self.assertRaisesRegex(RegistryHistoryError, "history_anchor_signature_verification_failed"):
                verify_history_anchor(records, changed, public_key, "external-anchor-2026", "security-key-lifecycle")



    def test_history_anchor_uses_pinned_key_bytes_after_path_replacement(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            records, anchor, public_key = self._signed_anchor(root)
            other_private = root / "other-private.pem"
            replacement = root / "replacement-public.pem"
            subprocess.run(
                ["openssl", "genpkey", "-algorithm", "ED25519", "-out", str(other_private)],
                check=True, capture_output=True, timeout=15,
            )
            subprocess.run(
                ["openssl", "pkey", "-in", str(other_private), "-pubout", "-out", str(replacement)],
                check=True, capture_output=True, timeout=15,
            )
            real_run = trust_registry_history._run_bounded_process
            replaced = False

            def replace_key_before_verification(*args, **kwargs):
                nonlocal replaced
                command = args[0]
                if isinstance(command, list) and command[:3] == ["openssl", "pkeyutl", "-verify"]:
                    public_key.write_bytes(replacement.read_bytes())
                    replaced = True
                return real_run(*args, **kwargs)

            with patch(
                "trust_registry_history._run_bounded_process",
                side_effect=replace_key_before_verification,
            ):
                report = verify_history_anchor(records, anchor, public_key, "external-anchor-2026", "security-key-lifecycle")
            self.assertTrue(replaced)
            self.assertEqual(report["status"], "signed_checkpoint_verified")


    def test_history_anchor_timestamps_exact_signature_bytes(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            records, anchor, public_key = self._signed_anchor(Path(temp_dir))
            token_path = Path(temp_dir) / "response.tsr"
            ca_path = Path(temp_dir) / "ca.pem"
            token_path.write_bytes(b"synthetic response")
            ca_path.write_bytes(b"synthetic trust root")
            expected_signature = base64.b64decode(anchor["signature"], validate=True)
            timestamp_report = {
                "status": "verified",
                "gen_time": "2026-11-28T12:00:00+00:00",
                "verification": "openssl_ts_verify_with_host_supplied_ca",
            }
            with patch(
                "trust_registry_history.verify_rfc3161_timestamp",
                return_value=timestamp_report,
            ) as verify_timestamp:
                report = verify_history_anchor(
                    records, anchor, public_key, "external-anchor-2026", "security-key-lifecycle",
                    timestamp_response=token_path, timestamp_ca_file=ca_path,
                )
            self.assertEqual(verify_timestamp.call_args.args[0], expected_signature)
            self.assertEqual(report["timestamp"]["status"], "verified")

    def test_history_anchor_requires_tsa_revocation_crls_when_policy_enabled(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            records, anchor, public_key = self._signed_anchor(root)
            response = root / "response.tsr"
            ca_file = root / "trusted-ca.pem"
            response.write_bytes(b"synthetic timestamp response")
            ca_file.write_bytes(b"synthetic trusted CA")

            with self.assertRaisesRegex(
                RegistryHistoryError, "tsa_revocation_crls_required"
            ):
                verify_history_anchor(
                    records,
                    anchor,
                    public_key,
                    "external-anchor-2026",
                    "security-key-lifecycle",
                    timestamp_response=response,
                    timestamp_ca_file=ca_file,
                    require_tsa_revocation=True,
                )

    def test_history_anchor_requires_trusted_timestamp_when_revocation_is_mandatory(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            records, anchor, public_key = self._signed_anchor(Path(temp_dir))

            with self.assertRaisesRegex(
                RegistryHistoryError, "tsa_revocation_requires_trusted_timestamp"
            ):
                verify_history_anchor(
                    records,
                    anchor,
                    public_key,
                    "external-anchor-2026",
                    "security-key-lifecycle",
                    require_tsa_revocation=True,
                )

    def _assert_rfc3161_not_yet_valid_rejected(
        self,
        data: bytes,
        response: Path,
        trusted_ca: Path,
        untrusted_chain: Path | None = None,
        audit_time: datetime | None = None,
    ) -> None:
        real_run = trust_registry_history._run_bounded_process
        verifier_stderr: list[str] = []

        def capture_verifier(command, *args, **kwargs):
            result = real_run(command, *args, **kwargs)
            if command[:3] == ["openssl", "ts", "-verify"]:
                verifier_stderr.append(result.stderr or "")
            return result

        with patch(
            "trust_registry_history._run_bounded_process",
            side_effect=capture_verifier,
        ):
            with self.assertRaisesRegex(
                RegistryHistoryError,
                "rfc3161_signature_or_trust_verification_failed",
            ):
                verify_rfc3161_timestamp(
                    data,
                    response,
                    trusted_ca,
                    untrusted_chain_file=untrusted_chain,
                    now=audit_time or datetime.now(timezone.utc),
                )
        self.assertTrue(verifier_stderr, "OpenSSL timestamp verifier was not reached")
        self.assertRegex(
            "\n".join(verifier_stderr).lower(),
            r"not yet valid|certificate is not yet valid",
        )

    def test_rfc3161_rejects_tsa_certificate_not_yet_valid_at_gen_time(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            tsa = LocalRfc3161TSA(root)
            data = b"TSA signer must be valid at authenticated genTime"
            issued_at = datetime.now(timezone.utc)
            alternate = tsa.reissue_certificate_with_validity(
                tsa.tsa_cert,
                tsa.ca_key,
                root / "tsa-not-yet-valid.pem",
                issued_at + timedelta(hours=1),
                issued_at + timedelta(days=2),
            )
            # Install the controlled certificate before token issuance so the
            # CMS ESSCertID hashes the same certificate that is embedded.
            tsa.tsa_cert.write_bytes(alternate.read_bytes())
            response = tsa.issue(data)
            self._assert_rfc3161_not_yet_valid_rejected(
                data, response, tsa.ca_cert, audit_time=issued_at + timedelta(minutes=10)
            )

    def test_rfc3161_accepts_tsa_valid_at_gen_time_after_audit_time_expiry(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            tsa = LocalRfc3161TSA(root)
            data = b"historical TSA validity is evaluated at genTime"
            issued_at = datetime.now(timezone.utc)
            alternate = tsa.reissue_certificate_with_validity(
                tsa.tsa_cert,
                tsa.ca_key,
                root / "tsa-expired-at-audit.pem",
                issued_at - timedelta(days=1),
                issued_at + timedelta(hours=1),
            )
            # Keep the CMS ESSCertID bound to the certificate used for signing.
            tsa.tsa_cert.write_bytes(alternate.read_bytes())
            response = tsa.issue(data)
            report = verify_rfc3161_timestamp(
                data,
                response,
                tsa.ca_cert,
                now=issued_at + timedelta(hours=2),
            )
            self.assertEqual(report["status"], "verified")
    def test_rfc3161_rejects_root_ca_not_yet_valid_at_gen_time(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            tsa = LocalRfc3161TSA(root)
            data = b"trusted root CA must be valid at authenticated genTime"
            issued_at = datetime.now(timezone.utc)
            alternate = tsa.reissue_certificate_with_validity(
                tsa.ca_cert,
                tsa.ca_key,
                root / "root-not-yet-valid.pem",
                issued_at + timedelta(hours=1),
                issued_at + timedelta(days=2),
            )
            tsa.ca_cert.write_bytes(alternate.read_bytes())
            response = tsa.issue(data)
            self._assert_rfc3161_not_yet_valid_rejected(
                data, response, tsa.ca_cert,
                audit_time=issued_at + timedelta(minutes=10),
            )

    def test_rfc3161_accepts_root_ca_valid_at_gen_time_after_audit_time_expiry(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            tsa = LocalRfc3161TSA(root)
            data = b"historical trust root validity is evaluated at genTime"
            issued_at = datetime.now(timezone.utc)
            alternate = tsa.reissue_certificate_with_validity(
                tsa.ca_cert,
                tsa.ca_key,
                root / "root-expired-at-audit.pem",
                issued_at - timedelta(days=1),
                issued_at + timedelta(hours=1),
            )
            tsa.ca_cert.write_bytes(alternate.read_bytes())
            response = tsa.issue(data)
            report = verify_rfc3161_timestamp(
                data,
                response,
                tsa.ca_cert,
                now=issued_at + timedelta(hours=2),
            )
            self.assertEqual(report["status"], "verified")

    def test_rfc3161_rejects_intermediate_not_yet_valid_at_gen_time(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            tsa = LocalRfc3161TSA(root)
            issued_at = datetime.now(timezone.utc)
            intermediate = tsa.issue_intermediate_ca("not-yet-valid-intermediate")
            intermediate = tsa.reissue_certificate_with_validity(
                intermediate,
                tsa.ca_key,
                root / "intermediate-not-yet-valid.pem",
                issued_at + timedelta(hours=1),
                issued_at + timedelta(days=2),
            )
            tsa.configure_tsa_through_intermediate(intermediate, "DNS:tsa.example.test")
            data = b"intermediate CA must be valid at authenticated genTime"
            response = tsa.issue(data)
            self._assert_rfc3161_not_yet_valid_rejected(
                data,
                response,
                tsa.ca_cert,
                untrusted_chain=intermediate,
                audit_time=issued_at + timedelta(minutes=10),
            )

    def test_rfc3161_accepts_intermediate_valid_at_gen_time_after_audit_time_expiry(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            tsa = LocalRfc3161TSA(root)
            issued_at = datetime.now(timezone.utc)
            intermediate = tsa.issue_intermediate_ca("historical-intermediate")
            intermediate = tsa.reissue_certificate_with_validity(
                intermediate,
                tsa.ca_key,
                root / "intermediate-expired-at-audit.pem",
                issued_at - timedelta(days=1),
                issued_at + timedelta(hours=1),
            )
            tsa.configure_tsa_through_intermediate(intermediate, "DNS:tsa.example.test")
            data = b"historical intermediate validity is evaluated at genTime"
            response = tsa.issue(data)
            report = verify_rfc3161_timestamp(
                data,
                response,
                tsa.ca_cert,
                untrusted_chain_file=intermediate,
                now=issued_at + timedelta(hours=2),
            )
            self.assertEqual(report["status"], "verified")

    def test_rfc3161_timestamp_checks_real_historical_and_current_crls(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            ca_key = root / "ca.key"
            ca_cert = root / "ca.pem"
            tsa_key = root / "tsa.key"
            tsa_csr = root / "tsa.csr"
            tsa_cert = root / "tsa.pem"
            ca_config = root / "ca.cnf"
            tsa_config = root / "tsa.cnf"
            index = root / "index.txt"
            serial = root / "serial"
            crlnumber = root / "crlnumber"
            new_certs = root / "newcerts"
            historical_crl = root / "historical.crl"
            current_crl = root / "current.crl"
            data_path = root / "statement.json"
            request_path = root / "request.tsq"
            response_path = root / "response.tsr"
            data = b'{"checkpoint":{"event_count":1,"head_sha256":"abc"}}'
            data_path.write_bytes(data)
            index.write_text("", encoding="ascii")
            serial.write_text("1000\n", encoding="ascii")
            crlnumber.write_text("1000\n", encoding="ascii")
            new_certs.mkdir()

            def run_openssl(*args: str) -> None:
                completed = subprocess.run(
                    ["openssl", *args], check=False, capture_output=True,
                    text=True, timeout=30,
                )
                if completed.returncode != 0:
                    self.fail(
                        f"OpenSSL command failed: {args!r}; "
                        f"stdout={completed.stdout}; stderr={completed.stderr}"
                    )

            run_openssl(
                "req", "-x509", "-newkey", "rsa:2048", "-nodes",
                "-keyout", str(ca_key), "-out", str(ca_cert),
                "-subj", "/CN=HOADF Ephemeral CRL Test Root", "-days", "3",
                "-addext", "basicConstraints=critical,CA:TRUE",
                "-addext", "keyUsage=critical,keyCertSign,cRLSign",
                "-addext", "subjectKeyIdentifier=hash",
            )
            ca_config.write_text(
                "[ ca ]\n"
                "default_ca = CA_default\n"
                "[ CA_default ]\n"
                f"database = {index}\n"
                f"new_certs_dir = {new_certs}\n"
                f"certificate = {ca_cert}\n"
                f"private_key = {ca_key}\n"
                f"serial = {serial}\n"
                f"crlnumber = {crlnumber}\n"
                "default_md = sha256\n"
                "default_days = 2\n"
                "default_crl_days = 2\n"
                "crl_extensions = crl_ext\n"
                "policy = policy_any\n"
                "x509_extensions = v3_tsa\n"
                "[ crl_ext ]\n"
                "authorityKeyIdentifier = keyid:always\n"
                "[ policy_any ]\n"
                "commonName = supplied\n"
                "[ v3_tsa ]\n"
                "basicConstraints = critical,CA:FALSE\n"
                "keyUsage = critical,digitalSignature,nonRepudiation\n"
                "extendedKeyUsage = critical,timeStamping\n"
                "subjectKeyIdentifier = hash\n"
                "authorityKeyIdentifier = keyid,issuer\n",
                encoding="utf-8",
            )
            run_openssl(
                "req", "-new", "-newkey", "rsa:2048", "-nodes",
                "-keyout", str(tsa_key), "-out", str(tsa_csr),
                "-subj", "/CN=HOADF Ephemeral CRL Test TSA",
            )
            run_openssl(
                "ca", "-batch", "-config", str(ca_config), "-in", str(tsa_csr),
                "-out", str(tsa_cert), "-extensions", "v3_tsa",
            )
            run_openssl(
                "ca", "-gencrl", "-config", str(ca_config),
                "-out", str(historical_crl),
            )
            tsa_config.write_text(
                "[ tsa ]\n"
                "default_tsa = tsa_config1\n"
                "[ tsa_config1 ]\n"
                f"serial = {root / 'tsa-serial'}\n"
                "crypto_device = builtin\n"
                f"signer_cert = {tsa_cert}\n"
                f"certs = {ca_cert}\n"
                f"signer_key = {tsa_key}\n"
                "signer_digest = sha256\n"
                "default_policy = 1.2.3.4.1\n"
                "digests = sha256, sha384, sha512\n"
                "accuracy = secs:1\n"
                "ordering = yes\n"
                "tsa_name = yes\n"
                "ess_cert_id_chain = no\n",
                encoding="utf-8",
            )
            (root / "tsa-serial").write_text("01\n", encoding="ascii")
            run_openssl(
                "ts", "-query", "-data", str(data_path), "-sha256", "-cert",
                "-out", str(request_path),
            )
            run_openssl(
                "ts", "-reply", "-config", str(tsa_config), "-queryfile",
                str(request_path), "-out", str(response_path),
            )
            # A real, CA-signed CRL with no revoked entries must allow verification.
            run_openssl(
                "ca", "-gencrl", "-config", str(ca_config),
                "-out", str(current_crl),
            )
            now = datetime.now(timezone.utc)
            accepted = verify_rfc3161_timestamp(
                data, response_path, ca_cert, tsa_cert,
                historical_tsa_crl_file=historical_crl,
                current_tsa_crl_file=current_crl,
                require_tsa_revocation=True,
                now=now,
            )
            self.assertEqual(accepted["status"], "verified")

            self.assertEqual(
                accepted["tsa_revocation"],
                "historical_and_current_crl_verified_for_tsa_and_intermediates",
            )

            # OpenSSL accepts the first valid certificate and silently ignores
            # a malformed trailing PEM certificate block. The application must
            # reject the malformed trust bundle before using that partial parse.
            malformed_ca_bundle = root / "malformed-ca-bundle.pem"
            malformed_ca_bundle.write_bytes(
                ca_cert.read_bytes()
                + b"\n-----BEGIN CERTIFICATE-----\nnot-base64!\n"
            )
            with self.assertRaisesRegex(
                RegistryHistoryError, "timestamp_trust_bundle_invalid"
            ):
                verify_rfc3161_timestamp(
                    data, response_path, malformed_ca_bundle, tsa_cert,
                    historical_tsa_crl_file=historical_crl,
                    current_tsa_crl_file=current_crl,
                    require_tsa_revocation=True,
                    now=now,
                )

            # A newer CRL with a reused/lower number is a rollback even when
            # both CRLs are currently inside their validity windows.
            time.sleep(1.1)
            crlnumber.write_text("1000\n", encoding="ascii")
            run_openssl(
                "ca", "-gencrl", "-config", str(ca_config),
                "-out", str(current_crl),
            )
            with self.assertRaisesRegex(
                RegistryHistoryError, "current_tsa_crl_number_rollback"
            ):
                verify_rfc3161_timestamp(
                    data, response_path, ca_cert, tsa_cert,
                    historical_tsa_crl_file=historical_crl,
                    current_tsa_crl_file=current_crl,
                    require_tsa_revocation=True,
                    now=datetime.now(timezone.utc),
                )
            crlnumber.write_text("1001\n", encoding="ascii")
            run_openssl(
                "ca", "-gencrl", "-config", str(ca_config),
                "-out", str(current_crl),
            )

            # A strictly lower CRL number must be rejected independently of
            # the already-covered equal-number / changed-thisUpdate case.
            crlnumber.write_text("0FFF\n", encoding="ascii")
            run_openssl(
                "ca", "-gencrl", "-config", str(ca_config),
                "-out", str(current_crl),
            )
            with self.assertRaisesRegex(
                RegistryHistoryError, "current_tsa_crl_number_rollback"
            ):
                verify_rfc3161_timestamp(
                    data, response_path, ca_cert, tsa_cert,
                    historical_tsa_crl_file=historical_crl,
                    current_tsa_crl_file=current_crl,
                    require_tsa_revocation=True,
                    now=datetime.now(timezone.utc),
                )

            # A higher number does not legitimize a CRL whose thisUpdate
            # moves backwards. Keep nextUpdate in the future so the failure
            # is specifically the rollback comparison, not CRL staleness.
            backdated_now = datetime.now(timezone.utc)
            backdated_last_update = (
                backdated_now - timedelta(minutes=1)
            ).strftime("%Y%m%d%H%M%SZ")
            future_next_update = (
                backdated_now + timedelta(days=2)
            ).strftime("%Y%m%d%H%M%SZ")
            crlnumber.write_text("1001\n", encoding="ascii")
            run_openssl(
                "ca", "-gencrl", "-config", str(ca_config),
                "-crl_lastupdate", backdated_last_update,
                "-crl_nextupdate", future_next_update,
                "-out", str(current_crl),
            )
            with self.assertRaisesRegex(
                RegistryHistoryError, "current_tsa_crl_number_rollback"
            ):
                verify_rfc3161_timestamp(
                    data, response_path, ca_cert, tsa_cert,
                    historical_tsa_crl_file=historical_crl,
                    current_tsa_crl_file=current_crl,
                    require_tsa_revocation=True,
                    now=datetime.now(timezone.utc),
                )

            # Restore a fresh, monotonically numbered current CRL for the
            # subsequent expiry and revocation checks in this integration test.
            crlnumber.write_text("1002\n", encoding="ascii")
            run_openssl(
                "ca", "-gencrl", "-config", str(ca_config),
                "-out", str(current_crl),
            )

            # A correctly signed but expired current CRL must not be accepted.
            with self.assertRaisesRegex(
                RegistryHistoryError,
                "current_tsa_crl_stale_or_not_yet_valid",
            ):
                verify_rfc3161_timestamp(
                    data, response_path, ca_cert, tsa_cert,
                    historical_tsa_crl_file=historical_crl,
                    current_tsa_crl_file=current_crl,
                    require_tsa_revocation=True,
                    now=now + timedelta(days=3),
                )

            # Revoke the TSA signer after the timestamp was issued. The historical
            # CRL still validates at genTime, but policy deliberately rejects the
            # certificate when the fresh current CRL reports it revoked.
            generation_time = datetime.fromisoformat(
                accepted["gen_time"].replace("Z", "+00:00")
            )
            # OpenSSL CA database records revocationDate only to whole seconds.
            # Ensure revocation occurs in a strictly later second than genTime.
            wait_seconds = (
                generation_time.replace(microsecond=0)
                + timedelta(seconds=1)
                - datetime.now(timezone.utc)
            ).total_seconds()
            if wait_seconds > 0:
                time.sleep(wait_seconds)
            run_openssl("ca", "-config", str(ca_config), "-revoke", str(tsa_cert))
            revoked_rows = [
                line.split("\t")
                for line in index.read_text(encoding="ascii").splitlines()
                if line.startswith("R\t")
            ]
            self.assertEqual(len(revoked_rows), 1)
            revocation_time = datetime.strptime(
                revoked_rows[0][2], "%y%m%d%H%M%SZ"
            ).replace(tzinfo=timezone.utc)
            self.assertGreater(
                revocation_time,
                generation_time,
                "fixture must revoke the TSA certificate after timestamp genTime",
            )
            run_openssl(
                "ca", "-gencrl", "-config", str(ca_config),
                "-out", str(current_crl),
            )
            with self.assertRaisesRegex(
                RegistryHistoryError,
                "current_tsa_certificate_or_intermediate_revoked_or_crl_invalid",
            ):
                verify_rfc3161_timestamp(
                    data, response_path, ca_cert, tsa_cert,
                    historical_tsa_crl_file=historical_crl,
                    current_tsa_crl_file=current_crl,
                    require_tsa_revocation=True,
                    now=datetime.now(timezone.utc),
                )


    def test_rfc3161_rejects_delegated_crl_distribution_point(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            tsa = LocalRfc3161TSA(
                root, tsa_crl_issuer="HOADF Ephemeral Delegated CRL Issuer"
            )
            data = b"delegated CRL distribution point must fail closed"
            response = tsa.issue(data)
            current_crl = tsa.generate_crl(root / "current.crl")

            # The supplied CRLs are valid and signed by the certificate issuer,
            # but the TSA certificate requires a delegated CRL issuer. The
            # application supports direct CRLs only and must not treat the
            # unrelated issuer-wide CRL as authoritative.
            with self.assertRaisesRegex(
                RegistryHistoryError,
                "rfc3161_delegated_crl_distribution_point_unsupported",
            ):
                verify_rfc3161_timestamp(
                    data,
                    response,
                    tsa.ca_cert,
                    tsa.tsa_cert,
                    historical_tsa_crl_file=tsa.historical_crl,
                    current_tsa_crl_file=current_crl,
                    require_tsa_revocation=True,
                    now=datetime.now(timezone.utc),
                )

    def test_rfc3161_rejects_mixed_direct_and_delegated_crl_distribution_points(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            tsa = LocalRfc3161TSA(root)
            tsa.configure_tsa_with_mixed_crl_distribution_points(
                "HOADF Ephemeral Mixed-DP Delegated Issuer"
            )
            data = b"mixed direct and delegated CRL distribution points must fail closed"
            response = tsa.issue(data)
            current_crl = tsa.generate_crl(root / "current.crl")

            # A direct DP must not hide a second DP that names a delegated
            # CRL issuer, because this verifier supports direct CRLs only.
            with self.assertRaisesRegex(
                RegistryHistoryError,
                "rfc3161_delegated_crl_distribution_point_unsupported",
            ):
                verify_rfc3161_timestamp(
                    data,
                    response,
                    tsa.ca_cert,
                    tsa.tsa_cert,
                    historical_tsa_crl_file=tsa.historical_crl,
                    current_tsa_crl_file=current_crl,
                    require_tsa_revocation=True,
                    now=datetime.now(timezone.utc),
                )

    def test_rfc3161_rejects_partial_reason_crl_distribution_point(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            tsa = LocalRfc3161TSA(root, tsa_crl_reasons="keyCompromise")
            data = b"partial CRL reason coverage must fail closed"
            response = tsa.issue(data)
            current_crl = tsa.generate_crl(root / "current.crl")

            # A CRL Distribution Point restricted to keyCompromise cannot
            # establish complete revocation status for all certificate reasons.
            # The supplied issuer CRLs are valid but contain no revoked entries.
            with self.assertRaisesRegex(
                RegistryHistoryError,
                "historical_tsa_revocation_or_crl_verification_failed",
            ):
                verify_rfc3161_timestamp(
                    data,
                    response,
                    tsa.ca_cert,
                    tsa.tsa_cert,
                    historical_tsa_crl_file=tsa.historical_crl,
                    current_tsa_crl_file=current_crl,
                    require_tsa_revocation=True,
                    now=datetime.now(timezone.utc),
                )

    def test_rfc3161_timestamp_rejects_revoked_intermediate_ca(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            root_key, root_cert = root / "root.key", root / "root.pem"
            int_key, int_csr, int_cert = root / "int.key", root / "int.csr", root / "int.pem"
            tsa_key, tsa_csr, tsa_cert = root / "tsa.key", root / "tsa.csr", root / "tsa.pem"
            data_path, request_path, response_path = (
                root / "statement.json", root / "request.tsq", root / "response.tsr"
            )
            root_db, int_db = root / "root-index.txt", root / "int-index.txt"
            root_new, int_new = root / "root-newcerts", root / "int-newcerts"
            root_serial, int_serial = root / "root-serial", root / "int-serial"
            root_crlnum, int_crlnum = root / "root-crlnum", root / "int-crlnum"
            root_new.mkdir()
            int_new.mkdir()
            root_db.write_text("", encoding="ascii")
            int_db.write_text("", encoding="ascii")
            root_serial.write_text("1000\n", encoding="ascii")
            int_serial.write_text("2000\n", encoding="ascii")
            root_crlnum.write_text("1000\n", encoding="ascii")
            int_crlnum.write_text("2000\n", encoding="ascii")
            data = b'{"checkpoint":{"event_count":2,"head_sha256":"intermediate"}}'
            data_path.write_bytes(data)

            def run_openssl(*args: str) -> None:
                result = subprocess.run(
                    ["openssl", *args], check=False, capture_output=True,
                    text=True, timeout=30,
                )
                if result.returncode:
                    self.fail(
                        f"OpenSSL command failed: {args!r}; "
                        f"stdout={result.stdout}; stderr={result.stderr}"                    )

            run_openssl(
                "req", "-x509", "-newkey", "rsa:2048", "-nodes",
                "-keyout", str(root_key), "-out", str(root_cert),
                "-subj", "/CN=Ephemeral Root CA", "-days", "5",
                "-addext", "basicConstraints=critical,CA:TRUE",
                "-addext", "keyUsage=critical,keyCertSign,cRLSign",
                "-addext", "subjectKeyIdentifier=hash",
            )
            root_config = root / "root.cnf"
            root_config.write_text(
                "[ ca ]\ndefault_ca = CA_default\n[ CA_default ]\n"
                f"database = {root_db}\nnew_certs_dir = {root_new}\n"
                f"certificate = {root_cert}\nprivate_key = {root_key}\n"
                f"serial = {root_serial}\ncrlnumber = {root_crlnum}\n"
                "default_md = sha256\ndefault_days = 4\ndefault_crl_days = 3\ncrl_extensions = crl_ext\n"
                "policy = policy_any\nx509_extensions = v3_intermediate\n[ crl_ext ]\nauthorityKeyIdentifier = keyid:always\n"
                "[ policy_any ]\ncommonName = supplied\n"
                "[ v3_intermediate ]\nbasicConstraints = critical,CA:TRUE,pathlen:0\n"
                "keyUsage = critical,keyCertSign,cRLSign\n"
                "subjectKeyIdentifier = hash\nauthorityKeyIdentifier = keyid,issuer\n",
                encoding="utf-8",
            )
            run_openssl(
                "req", "-new", "-newkey", "rsa:2048", "-nodes",
                "-keyout", str(int_key), "-out", str(int_csr),
                "-subj", "/CN=Ephemeral Intermediate CA",
            )
            run_openssl(
                "ca", "-batch", "-config", str(root_config), "-in", str(int_csr),
                "-out", str(int_cert), "-extensions", "v3_intermediate",
            )

            int_config = root / "intermediate.cnf"
            int_config.write_text(
                "[ ca ]\ndefault_ca = CA_default\n[ CA_default ]\n"
                f"database = {int_db}\nnew_certs_dir = {int_new}\n"
                f"certificate = {int_cert}\nprivate_key = {int_key}\n"
                f"serial = {int_serial}\ncrlnumber = {int_crlnum}\n"
                "default_md = sha256\ndefault_days = 3\ndefault_crl_days = 3\ncrl_extensions = crl_ext\n"
                "policy = policy_any\nx509_extensions = v3_tsa\n[ crl_ext ]\nauthorityKeyIdentifier = keyid:always\n"
                "[ policy_any ]\ncommonName = supplied\n"
                "[ v3_tsa ]\nbasicConstraints = critical,CA:FALSE\n"
                "keyUsage = critical,digitalSignature,nonRepudiation\n"
                "extendedKeyUsage = critical,timeStamping\n"
                "subjectKeyIdentifier = hash\nauthorityKeyIdentifier = keyid,issuer\n",
                encoding="utf-8",
            )
            run_openssl(
                "req", "-new", "-newkey", "rsa:2048", "-nodes",
                "-keyout", str(tsa_key), "-out", str(tsa_csr),
                "-subj", "/CN=Ephemeral TSA Signer",
            )
            run_openssl(
                "ca", "-batch", "-config", str(int_config), "-in", str(tsa_csr),
                "-out", str(tsa_cert), "-extensions", "v3_tsa",
            )

            historical_root = root / "historical-root.crl"
            historical_int = root / "historical-int.crl"
            current_root = root / "current-root.crl"
            current_int = root / "current-int.crl"
            historical_bundle = root / "historical-bundle.pem"
            current_bundle = root / "current-bundle.pem"
            run_openssl("ca", "-gencrl", "-config", str(root_config), "-out", str(historical_root))
            run_openssl("ca", "-gencrl", "-config", str(int_config), "-out", str(historical_int))

            # Prepare a cross-signed intermediate with the same subject and
            # public key, but a second issuer and a distinct Subject Key ID.
            # Its historical CRL is created before the timestamp is issued.
            cross_root_key = root / "cross-root.key"
            cross_root_cert = root / "cross-root.pem"
            cross_root_db = root / "cross-root-index.txt"
            cross_root_new = root / "cross-root-newcerts"
            cross_root_serial = root / "cross-root-serial"
            cross_root_crlnum = root / "cross-root-crlnum"
            cross_root_new.mkdir()
            cross_root_db.write_text("", encoding="ascii")
            cross_root_serial.write_text("3000\n", encoding="ascii")
            cross_root_crlnum.write_text("4000\n", encoding="ascii")
            run_openssl(
                "req", "-x509", "-newkey", "rsa:2048", "-nodes",
                "-keyout", str(cross_root_key), "-out", str(cross_root_cert),
                "-subj", "/CN=Ephemeral Cross-Signing Root", "-days", "5",
                "-addext", "basicConstraints=critical,CA:TRUE",
                "-addext", "keyUsage=critical,keyCertSign,cRLSign",
                "-addext", "subjectKeyIdentifier=hash",
            )
            cross_root_config = root / "cross-root.cnf"
            cross_root_config.write_text(
                "[ ca ]\ndefault_ca = CA_default\n[ CA_default ]\n"
                f"database = {cross_root_db}\nnew_certs_dir = {cross_root_new}\n"
                f"certificate = {cross_root_cert}\nprivate_key = {cross_root_key}\n"
                f"serial = {cross_root_serial}\ncrlnumber = {cross_root_crlnum}\n"
                "default_md = sha256\ndefault_days = 4\ndefault_crl_days = 3\n"
                "crl_extensions = crl_ext\npolicy = policy_any\n"
                "x509_extensions = v3_intermediate\n"
                "[ crl_ext ]\nauthorityKeyIdentifier = keyid:always\n"
                "[ policy_any ]\ncommonName = supplied\n"
                "[ v3_intermediate ]\n"
                "basicConstraints = critical,CA:TRUE,pathlen:0\n"
                "keyUsage = critical,keyCertSign,cRLSign\n"
                "subjectKeyIdentifier = 01:02:03:04:05:06:07:08\n"
                "authorityKeyIdentifier = keyid,issuer\n",
                encoding="utf-8",
            )
            cross_int_cert = root / "cross-signed-intermediate.pem"
            run_openssl(
                "ca", "-batch", "-config", str(cross_root_config),
                "-in", str(int_csr), "-out", str(cross_int_cert),
                "-extensions", "v3_intermediate",
            )
            historical_cross_root = root / "historical-cross-root.crl"
            current_cross_root = root / "current-cross-root.crl"
            run_openssl(
                "ca", "-gencrl", "-config", str(cross_root_config),
                "-out", str(historical_cross_root),
            )

            tsa_config = root / "tsa.cnf"
            tsa_serial = root / "tsa-serial"
            tsa_serial.write_text("01\n", encoding="ascii")
            tsa_config.write_text(
                "[ tsa ]\ndefault_tsa = tsa_config1\n[ tsa_config1 ]\n"
                f"serial = {tsa_serial}\ncrypto_device = builtin\n"
                f"signer_cert = {tsa_cert}\n"
                f"signer_key = {tsa_key}\nsigner_digest = sha256\n"
                "default_policy = 1.2.3.4.1\ndigests = sha256, sha384, sha512\n"
                "accuracy = secs:1\nordering = yes\ntsa_name = yes\ness_cert_id_chain = no\n",
                encoding="utf-8",
            )
            run_openssl(
                "ts", "-query", "-data", str(data_path), "-sha256", "-cert",
                "-out", str(request_path),
            )
            run_openssl(
                "ts", "-reply", "-config", str(tsa_config), "-queryfile",
                str(request_path), "-out", str(response_path),
            )
            # Prove the intermediate is not embedded in CMS: it is supplied
            # exclusively through the external untrusted-chain input below.
            token_path = root / "timestamp-token.der"
            token_certificates = root / "token-certificates.pem"
            run_openssl(
                "ts", "-reply", "-in", str(response_path),
                "-token_out", "-out", str(token_path),
            )
            run_openssl(
                "pkcs7", "-inform", "DER", "-in", str(token_path),
                "-print_certs", "-out", str(token_certificates),
            )
            embedded_certificates = token_certificates.read_bytes()
            # The issuer DN names the intermediate CA even when that CA's
            # certificate is absent. Count PEM certificate blocks instead.
            self.assertEqual(
                embedded_certificates.count(b"-----BEGIN CERTIFICATE-----"), 1
            )
            self.assertIn(b"subject=CN=Ephemeral TSA Signer", embedded_certificates)
            run_openssl("ca", "-gencrl", "-config", str(root_config), "-out", str(current_root))
            run_openssl("ca", "-gencrl", "-config", str(int_config), "-out", str(current_int))

            run_openssl(
                "ca", "-gencrl", "-config", str(cross_root_config),
                "-out", str(current_cross_root),
            )
            historical_bundle.write_bytes(historical_root.read_bytes() + historical_int.read_bytes())
            current_bundle.write_bytes(current_root.read_bytes() + current_int.read_bytes())
            now = datetime.now(timezone.utc)
            accepted = verify_rfc3161_timestamp(
                data, response_path, root_cert, int_cert,
                historical_tsa_crl_file=historical_bundle,
                current_tsa_crl_file=current_bundle,
                require_tsa_revocation=True, now=now,
            )
            self.assertEqual(accepted["status"], "verified")

            # Both cross-signed paths are supplied. The valid token follows the
            # original intermediate, but revocation validation must also check
            # the alternate intermediate candidate rather than silently
            # accepting only the path selected for the TSA signer.
            cross_chain_file = root / "cross-signed-chain.pem"
            cross_chain_file.write_bytes(
                int_cert.read_bytes() + cross_int_cert.read_bytes()
            )
            cross_trust_file = root / "cross-signed-trust-roots.pem"
            cross_trust_file.write_bytes(
                root_cert.read_bytes() + cross_root_cert.read_bytes()
            )
            cross_historical_bundle = root / "cross-historical-bundle.pem"
            cross_historical_bundle.write_bytes(
                historical_root.read_bytes()
                + historical_cross_root.read_bytes()
                + historical_int.read_bytes()
            )
            cross_current_bundle = root / "cross-current-bundle.pem"
            cross_current_bundle.write_bytes(
                current_root.read_bytes()
                + current_cross_root.read_bytes()
                + current_int.read_bytes()
            )
            cross_accepted = verify_rfc3161_timestamp(
                data, response_path, cross_trust_file, cross_chain_file,
                historical_tsa_crl_file=cross_historical_bundle,
                current_tsa_crl_file=cross_current_bundle,
                require_tsa_revocation=True, now=now,
            )
            self.assertEqual(cross_accepted["status"], "verified")

            # Each supplied cross-signed intermediate candidate must have its
            # own issuer CRL in both time windows. Omitting only the cross-root
            # CRL must fail even though the original path remains fully covered.
            historical_without_cross_issuer_crl = root / "cross-historical-missing-issuer-crl.pem"
            historical_without_cross_issuer_crl.write_bytes(
                historical_root.read_bytes() + historical_int.read_bytes()
            )
            with self.assertRaisesRegex(
                RegistryHistoryError,
                "historical_tsa_revocation_or_crl_verification_failed",
            ):
                verify_rfc3161_timestamp(
                    data, response_path, cross_trust_file, cross_chain_file,
                    historical_tsa_crl_file=historical_without_cross_issuer_crl,
                    current_tsa_crl_file=cross_current_bundle,
                    require_tsa_revocation=True, now=now,
                )

            current_without_cross_issuer_crl = root / "cross-current-missing-issuer-crl.pem"
            current_without_cross_issuer_crl.write_bytes(
                current_root.read_bytes() + current_int.read_bytes()
            )
            with self.assertRaisesRegex(
                RegistryHistoryError,
                "current_tsa_certificate_or_intermediate_revoked_or_crl_invalid",
            ):
                verify_rfc3161_timestamp(
                    data, response_path, cross_trust_file, cross_chain_file,
                    historical_tsa_crl_file=cross_historical_bundle,
                    current_tsa_crl_file=current_without_cross_issuer_crl,
                    require_tsa_revocation=True, now=now,
                )

            # Revoke only the cross-signed intermediate. The TSA token still
            # chains through the original intermediate, but verification must
            # reject the supplied alternate path because its own CRL reports
            # that certificate as revoked.
            run_openssl(
                "ca", "-config", str(cross_root_config),
                "-revoke", str(cross_int_cert),
            )
            run_openssl(
                "ca", "-gencrl", "-config", str(cross_root_config),
                "-out", str(current_cross_root),
            )
            cross_current_bundle.write_bytes(
                current_root.read_bytes()
                + current_cross_root.read_bytes()
                + current_int.read_bytes()
            )
            with self.assertRaisesRegex(
                RegistryHistoryError,
                "current_tsa_certificate_or_intermediate_revoked_or_crl_invalid",
            ):
                verify_rfc3161_timestamp(
                    data, response_path, cross_trust_file, cross_chain_file,
                    historical_tsa_crl_file=cross_historical_bundle,
                    current_tsa_crl_file=cross_current_bundle,
                    require_tsa_revocation=True,
                    now=datetime.now(timezone.utc),
                )

            # Build a second intermediate certificate with the same subject and
            # public key, but a deliberately different Subject Key Identifier.
            # Its CRL is correctly signed by the intermediate private key and
            # has the same issuer DN, while its AKI does not identify int_cert.
            mismatch_db = root / "mismatch-index.txt"
            mismatch_new = root / "mismatch-newcerts"
            mismatch_serial = root / "mismatch-serial"
            mismatch_crlnum = root / "mismatch-crlnum"
            mismatch_new.mkdir()
            mismatch_db.write_text("", encoding="ascii")
            mismatch_serial.write_text("3000\n", encoding="ascii")
            mismatch_crlnum.write_text("3000\n", encoding="ascii")
            mismatch_config = root / "mismatch-intermediate.cnf"
            mismatch_config.write_text(
                "[ ca ]\ndefault_ca = CA_default\n[ CA_default ]\n"
                f"database = {mismatch_db}\nnew_certs_dir = {mismatch_new}\n"
                f"certificate = {root_cert}\nprivate_key = {root_key}\n"
                f"serial = {mismatch_serial}\ncrlnumber = {mismatch_crlnum}\n"
                "default_md = sha256\ndefault_days = 3\ndefault_crl_days = 3\n"
                "crl_extensions = crl_ext\npolicy = policy_any\n"
                "x509_extensions = v3_intermediate\n"
                "[ crl_ext ]\nauthorityKeyIdentifier = keyid:always\n"
                "[ policy_any ]\ncommonName = supplied\n"
                "[ v3_intermediate ]\nbasicConstraints = critical,CA:TRUE,pathlen:0\n"
                "keyUsage = critical,keyCertSign,cRLSign\n"
                "subjectKeyIdentifier = 01:02:03:04:05:06:07:08\n"
                "authorityKeyIdentifier = keyid,issuer\n",
                encoding="utf-8",
            )
            mismatch_cert = root / "mismatched-ski-intermediate.pem"
            run_openssl(
                "ca", "-batch", "-config", str(mismatch_config), "-in", str(int_csr),
                "-out", str(mismatch_cert), "-extensions", "v3_intermediate",
            )
            mismatch_crl = root / "mismatched-aki.crl"
            mismatch_config.write_text(
                mismatch_config.read_text(encoding="utf-8").replace(
                    f"certificate = {root_cert}", f"certificate = {mismatch_cert}"
                ).replace(
                    f"private_key = {root_key}", f"private_key = {int_key}"
                ),
                encoding="utf-8",
            )
            run_openssl("ca", "-gencrl", "-config", str(mismatch_config), "-out", str(mismatch_crl))
            current_bundle.write_bytes(current_root.read_bytes() + mismatch_crl.read_bytes())
            with self.assertRaisesRegex(
                RegistryHistoryError,
                "current_tsa_certificate_or_intermediate_revoked_or_crl_invalid",
            ):
                verify_rfc3161_timestamp(
                    data, response_path, root_cert, int_cert,
                    historical_tsa_crl_file=historical_bundle,
                    current_tsa_crl_file=current_bundle,
                    require_tsa_revocation=True, now=datetime.now(timezone.utc),
                )
            current_bundle.write_bytes(current_root.read_bytes() + current_int.read_bytes())

            # The CRL signature may be cryptographically valid while the
            # issuer certificate does not authorize CRL signing. OpenSSL must
            # reject that issuer through its cRLSign keyUsage requirement.
            no_crlsign_db = root / "no-crlsign-index.txt"
            no_crlsign_new = root / "no-crlsign-newcerts"
            no_crlsign_serial = root / "no-crlsign-serial"
            no_crlsign_crlnum = root / "no-crlsign-crlnum"
            no_crlsign_new.mkdir()
            no_crlsign_db.write_text("", encoding="ascii")
            no_crlsign_serial.write_text("1000\n", encoding="ascii")
            no_crlsign_crlnum.write_text("4000\n", encoding="ascii")
            no_crlsign_config = root / "no-crlsign-intermediate.cnf"
            no_crlsign_config.write_text(
                mismatch_config.read_text(encoding="utf-8")
                .replace(f"database = {mismatch_db}", f"database = {no_crlsign_db}")
                .replace(f"new_certs_dir = {mismatch_new}", f"new_certs_dir = {no_crlsign_new}")
                .replace(f"certificate = {mismatch_cert}", f"certificate = {root_cert}")
                .replace(f"private_key = {int_key}", f"private_key = {root_key}")
                .replace(f"serial = {mismatch_serial}", f"serial = {no_crlsign_serial}")
                .replace(f"crlnumber = {mismatch_crlnum}", f"crlnumber = {no_crlsign_crlnum}")
                .replace(
                    "keyUsage = critical,keyCertSign,cRLSign",
                    "keyUsage = critical,keyCertSign",
                )
                .replace(
                    "subjectKeyIdentifier = 01:02:03:04:05:06:07:08",
                    "subjectKeyIdentifier = hash",
                ),
                encoding="utf-8",
            )
            no_crlsign_cert = root / "no-crlsign-intermediate.pem"
            run_openssl(
                "ca", "-batch", "-config", str(no_crlsign_config),
                "-in", str(int_csr), "-out", str(no_crlsign_cert),
                "-extensions", "v3_intermediate",
                "-startdate",
                (datetime.now(timezone.utc) - timedelta(days=1)).strftime("%y%m%d%H%M%SZ"),
            )
            with self.assertRaisesRegex(
                RegistryHistoryError,
                "historical_tsa_revocation_or_crl_verification_failed",
            ):
                verify_rfc3161_timestamp(
                    data, response_path, root_cert, no_crlsign_cert,
                    historical_tsa_crl_file=historical_bundle,
                    current_tsa_crl_file=current_bundle,
                    require_tsa_revocation=True, now=datetime.now(timezone.utc),
                )

            # A CRL signer certificate must also be a CA. cRLSign alone
            # must not make a non-CA certificate a valid CRL issuer. Use a
            # separate CA database so the same subject can be re-issued.
            no_ca_db = root / "no-ca-index.txt"
            no_ca_new = root / "no-ca-newcerts"
            no_ca_serial = root / "no-ca-serial"
            no_ca_crlnum = root / "no-ca-crlnum"
            no_ca_new.mkdir()
            no_ca_db.write_text("", encoding="ascii")
            no_ca_serial.write_text("1000\n", encoding="ascii")
            no_ca_crlnum.write_text("5000\n", encoding="ascii")
            no_ca_config = root / "no-ca-intermediate.cnf"
            no_ca_config.write_text(
                no_crlsign_config.read_text(encoding="utf-8")
                .replace(f"database = {no_crlsign_db}", f"database = {no_ca_db}")
                .replace(f"new_certs_dir = {no_crlsign_new}", f"new_certs_dir = {no_ca_new}")
                .replace(f"serial = {no_crlsign_serial}", f"serial = {no_ca_serial}")
                .replace(f"crlnumber = {no_crlsign_crlnum}", f"crlnumber = {no_ca_crlnum}")
                .replace(
                    "basicConstraints = critical,CA:TRUE,pathlen:0",
                    "basicConstraints = critical,CA:FALSE",
                )
                .replace(
                    "keyUsage = critical,keyCertSign",
                    "keyUsage = critical,digitalSignature,cRLSign",
                ),
                encoding="utf-8",
            )
            no_ca_cert = root / "no-ca-intermediate.pem"
            run_openssl(
                "ca", "-batch", "-config", str(no_ca_config),
                "-in", str(int_csr), "-out", str(no_ca_cert),
                "-extensions", "v3_intermediate",
                "-startdate",
                (datetime.now(timezone.utc) - timedelta(days=1)).strftime("%y%m%d%H%M%SZ"),
            )
            no_ca_crl_config = root / "no-ca-crl.cnf"
            no_ca_crl_config.write_text(
                no_ca_config.read_text(encoding="utf-8")
                .replace(f"certificate = {root_cert}", f"certificate = {no_ca_cert}")
                .replace(f"private_key = {root_key}", f"private_key = {int_key}"),
                encoding="utf-8",
            )
            no_ca_crl = root / "no-ca-intermediate.crl"
            run_openssl(
                "ca", "-gencrl", "-config", str(no_ca_crl_config),
                "-out", str(no_ca_crl),
            )
            no_ca_historical_bundle = root / "no-ca-historical-bundle.pem"
            no_ca_historical_bundle.write_bytes(
                historical_root.read_bytes() + no_ca_crl.read_bytes()
            )
            with self.assertRaisesRegex(
                RegistryHistoryError,
                "rfc3161_signature_or_trust_verification_failed",
            ):
                verify_rfc3161_timestamp(
                    data, response_path, root_cert, no_ca_cert,
                    historical_tsa_crl_file=no_ca_historical_bundle,
                    current_tsa_crl_file=current_bundle,
                    require_tsa_revocation=True, now=datetime.now(timezone.utc),
                )

            # A subordinate CA beneath a pathLenConstraint=0
            # intermediate is invalid, even if it signs a valid CRL.
            child_key = root / "pathlen-child.key"
            child_csr = root / "pathlen-child.csr"
            child_cert = root / "pathlen-child.pem"
            run_openssl(
                "req", "-new", "-newkey", "rsa:2048", "-nodes",
                "-keyout", str(child_key), "-out", str(child_csr),
                "-subj", "/CN=Path Length Child CA",
            )
            child_db = root / "pathlen-child-index.txt"
            child_new = root / "pathlen-child-newcerts"
            child_serial = root / "pathlen-child-serial"
            child_crlnum = root / "pathlen-child-crlnum"
            child_new.mkdir()
            child_db.write_text("", encoding="ascii")
            child_serial.write_text("5000\n", encoding="ascii")
            child_crlnum.write_text("5000\n", encoding="ascii")
            child_ca_config = root / "pathlen-child-ca.cnf"
            child_ca_config.write_text(
                "[ ca ]\ndefault_ca = CA_default\n[ CA_default ]\n"
                f"database = {child_db}\nnew_certs_dir = {child_new}\n"
                f"certificate = {int_cert}\nprivate_key = {int_key}\n"
                f"serial = {child_serial}\ncrlnumber = {child_crlnum}\n"
                "default_md = sha256\ndefault_days = 2\ndefault_crl_days = 2\n"
                "crl_extensions = crl_ext\npolicy = policy_any\n"
                "x509_extensions = v3_child\n"
                "[ crl_ext ]\nauthorityKeyIdentifier = keyid:always\n"
                "[ policy_any ]\ncommonName = supplied\n"
                "[ v3_child ]\nbasicConstraints = critical,CA:TRUE,pathlen:0\n"
                "keyUsage = critical,keyCertSign,cRLSign\n"
                "subjectKeyIdentifier = hash\nauthorityKeyIdentifier = keyid,issuer\n",
                encoding="utf-8",
            )
            run_openssl(
                "ca", "-batch", "-config", str(child_ca_config),
                "-in", str(child_csr), "-out", str(child_cert),
                "-extensions", "v3_child", "-startdate",
                (datetime.now(timezone.utc) - timedelta(days=1)).strftime("%y%m%d%H%M%SZ"),
            )
            # Generate the CRL with the child CA itself as issuer. The
            # parent CA config above is only used to issue child_cert.
            child_crl_config = root / "pathlen-child-crl.cnf"
            child_crl_config.write_text(
                child_ca_config.read_text(encoding="utf-8")
                .replace(f"certificate = {int_cert}", f"certificate = {child_cert}")
                .replace(f"private_key = {int_key}", f"private_key = {child_key}"),
                encoding="utf-8",
            )
            child_crl = root / "pathlen-child.crl"
            run_openssl(
                "ca", "-gencrl", "-config", str(child_crl_config),
                "-out", str(child_crl),
            )
            pathlen_chain = root / "pathlen-chain.pem"
            pathlen_chain.write_bytes(mismatch_cert.read_bytes() + child_cert.read_bytes())
            pathlen_current_bundle = root / "pathlen-current-bundle.pem"
            pathlen_current_bundle.write_bytes(
                current_root.read_bytes()
                + mismatch_crl.read_bytes()                + child_crl.read_bytes()
            )
            with self.assertRaisesRegex(
                RegistryHistoryError,
                "rfc3161_signature_or_trust_verification_failed",
            ):
                verify_rfc3161_timestamp(
                    data, response_path, root_cert, pathlen_chain,
                    historical_tsa_crl_file=historical_bundle,
                    current_tsa_crl_file=pathlen_current_bundle,
                    require_tsa_revocation=True, now=datetime.now(timezone.utc),
                )

            # Reproduce the stale-first-CRL bypass: two currently valid CRLs
            # from the same issuer, where the later CRL revokes the intermediate.
            # Keep the pre-revocation CRL for the duplicate-issuer regression
            # below, after the test revokes the intermediate exactly once.
            duplicate_old = root / "duplicate-old-root.crl"
            duplicate_old.write_bytes(current_root.read_bytes())

            # A CRL bundle must contain a valid CRL for each issuing CA in the
            # non-root TSA path. A valid CRL from only one issuer is insufficient.
            current_bundle.write_bytes(current_root.read_bytes())
            with self.assertRaisesRegex(
                RegistryHistoryError,
                "current_tsa_certificate_or_intermediate_revoked_or_crl_invalid",
            ):
                verify_rfc3161_timestamp(
                    data, response_path, root_cert, int_cert,
                    historical_tsa_crl_file=historical_bundle,
                    current_tsa_crl_file=current_bundle,
                    require_tsa_revocation=True, now=now,
                )

            current_bundle.write_bytes(current_int.read_bytes())
            with self.assertRaisesRegex(
                RegistryHistoryError,
                "current_tsa_certificate_or_intermediate_revoked_or_crl_invalid",
            ):
                verify_rfc3161_timestamp(
                    data, response_path, root_cert, int_cert,
                    historical_tsa_crl_file=historical_bundle,
                    current_tsa_crl_file=current_bundle,
                    require_tsa_revocation=True, now=now,
                )

            # The historical bundle has the same per-issuer completeness rule.
            current_bundle.write_bytes(current_root.read_bytes() + current_int.read_bytes())
            historical_bundle.write_bytes(historical_root.read_bytes())
            with self.assertRaisesRegex(
                RegistryHistoryError,
                "historical_tsa_revocation_or_crl_verification_failed",
            ):
                verify_rfc3161_timestamp(
                    data, response_path, root_cert, int_cert,
                    historical_tsa_crl_file=historical_bundle,
                    current_tsa_crl_file=current_bundle,
                    require_tsa_revocation=True, now=now,
                )

            historical_bundle.write_bytes(historical_int.read_bytes())
            with self.assertRaisesRegex(
                RegistryHistoryError,
                "historical_tsa_revocation_or_crl_verification_failed",
            ):
                verify_rfc3161_timestamp(
                    data, response_path, root_cert, int_cert,
                    historical_tsa_crl_file=historical_bundle,
                    current_tsa_crl_file=current_bundle,
                    require_tsa_revocation=True, now=now,
                )

            historical_bundle.write_bytes(historical_root.read_bytes() + historical_int.read_bytes())

            # A syntactically valid CRL from the wrong issuer must not stand in
            # for the intermediate CA's CRL. The root CRL alone is insufficient.
            current_bundle.write_bytes(current_root.read_bytes())
            with self.assertRaisesRegex(
                RegistryHistoryError,
                "current_tsa_certificate_or_intermediate_revoked_or_crl_invalid",
            ):
                verify_rfc3161_timestamp(
                    data, response_path, root_cert, int_cert,
                    historical_tsa_crl_file=historical_bundle,
                    current_tsa_crl_file=current_bundle,
                    require_tsa_revocation=True, now=now,
                )

            # Preserve a valid CRL structure while corrupting the intermediate
            # CRL's signature bytes; OpenSSL must reject the issuer signature.
            damaged_der = root / "damaged-intermediate.der"
            damaged_pem = root / "damaged-intermediate.crl"
            run_openssl(
                "crl", "-in", str(current_int), "-outform", "DER",
                "-out", str(damaged_der),
            )
            damaged_bytes = bytearray(damaged_der.read_bytes())
            damaged_bytes[-1] ^= 0x01
            damaged_der.write_bytes(damaged_bytes)
            run_openssl(
                "crl", "-inform", "DER", "-in", str(damaged_der),
                "-out", str(damaged_pem),
            )
            current_bundle.write_bytes(current_root.read_bytes() + damaged_pem.read_bytes())
            with self.assertRaisesRegex(
                RegistryHistoryError,
                "current_tsa_certificate_or_intermediate_revoked_or_crl_invalid",
            ):
                verify_rfc3161_timestamp(
                    data, response_path, root_cert, int_cert,
                    historical_tsa_crl_file=historical_bundle,
                    current_tsa_crl_file=current_bundle,
                    require_tsa_revocation=True, now=now,
                )

            # A malformed PEM CRL must fail during parsing, never be ignored.
            malformed_crl = b"-----BEGIN X509 CRL-----\nnot-a-valid-crl\n-----END X509 CRL-----\n"
            current_bundle.write_bytes(current_root.read_bytes() + malformed_crl)
            with self.assertRaisesRegex(
                RegistryHistoryError,
                "current_tsa_crl_invalid",
            ):
                verify_rfc3161_timestamp(
                    data, response_path, root_cert, int_cert,
                    historical_tsa_crl_file=historical_bundle,
                    current_tsa_crl_file=current_bundle,
                    require_tsa_revocation=True, now=now,
                )

            # Different CA keys may legitimately use the same issuer DN.
            # The CRL AKI must distinguish them; OpenSSL selects the CRL whose
            # AKI matches the actual issuer certificate.
            same_dn_alt_key = root / "same-dn-alternate-root.key"
            same_dn_alt_cert = root / "same-dn-alternate-root.pem"
            run_openssl(
                "req", "-x509", "-newkey", "rsa:2048", "-nodes",
                "-keyout", str(same_dn_alt_key), "-out", str(same_dn_alt_cert),
                "-subj", "/CN=Ephemeral Root CA", "-days", "5",
                "-addext", "basicConstraints=critical,CA:TRUE",
                "-addext", "keyUsage=critical,keyCertSign,cRLSign",
                "-addext", "subjectKeyIdentifier=hash",
            )
            # Keep the alternate CA's database and counters independent. A CRL
            # issued by its key must not inherit revocation entries from the
            # original CA merely because both certificates share the same DN.
            same_dn_alt_db = root / "same-dn-alternate-root-index.txt"
            same_dn_alt_new = root / "same-dn-alternate-root-newcerts"
            same_dn_alt_serial = root / "same-dn-alternate-root-serial"
            same_dn_alt_crlnum = root / "same-dn-alternate-root-crlnum"
            same_dn_alt_new.mkdir()
            same_dn_alt_db.write_text("", encoding="ascii")
            same_dn_alt_serial.write_text("3000\n", encoding="ascii")
            same_dn_alt_crlnum.write_text("3000\n", encoding="ascii")
            same_dn_alt_config = root / "same-dn-alternate-root.cnf"
            same_dn_alt_config.write_text(
                root_config.read_text(encoding="utf-8")
                .replace(f"database = {root_db}", f"database = {same_dn_alt_db}")
                .replace(f"new_certs_dir = {root_new}", f"new_certs_dir = {same_dn_alt_new}")
                .replace(f"certificate = {root_cert}", f"certificate = {same_dn_alt_cert}")
                .replace(f"private_key = {root_key}", f"private_key = {same_dn_alt_key}")
                .replace(f"serial = {root_serial}", f"serial = {same_dn_alt_serial}")
                .replace(f"crlnumber = {root_crlnum}", f"crlnumber = {same_dn_alt_crlnum}"),
                encoding="utf-8",
            )
            same_dn_alt_crl = root / "same-dn-alternate-root.crl"
            run_openssl(
                "ca", "-gencrl", "-config", str(same_dn_alt_config),
                "-out", str(same_dn_alt_crl),
            )
            # Verify the generated fixture really has the intended identity:
            # equal issuer DNs but different CRL AKIs.
            crl_details = []
            for crl_path in (current_root, same_dn_alt_crl):
                result = subprocess.run(
                    ["openssl", "crl", "-in", str(crl_path), "-noout", "-text"],
                    check=False, capture_output=True, text=True, timeout=30,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                lines = result.stdout.splitlines()
                issuer_line = next(
                    line.strip() for line in lines
                    if line.strip().startswith("Issuer:")
                )
                aki_header = next(
                    index for index, line in enumerate(lines)
                    if "X509v3 Authority Key Identifier" in line
                )
                aki_value = lines[aki_header + 1].strip()
                crl_details.append((issuer_line, aki_value))
            self.assertEqual(crl_details[0][0], crl_details[1][0])
            self.assertNotEqual(crl_details[0][1], crl_details[1][1])
            current_bundle.write_bytes(
                current_root.read_bytes()
                + same_dn_alt_crl.read_bytes()
                + current_int.read_bytes()
            )
            # The CRL was generated after the test's initial timestamp; refresh
            # the validation clock so this test does not classify it as future-dated.
            same_dn_now = datetime.now(timezone.utc)
            accepted_same_dn_keys = verify_rfc3161_timestamp(
                data, response_path, root_cert, int_cert,
                historical_tsa_crl_file=historical_bundle,
                current_tsa_crl_file=current_bundle,
                require_tsa_revocation=True, now=same_dn_now,
            )
            self.assertEqual(accepted_same_dn_keys["status"], "verified")
            current_bundle.write_bytes(current_root.read_bytes() + current_int.read_bytes())


            # Revoke the intermediate, then issue a CRL from an alternate
            # CA certificate with the same key and an equivalent issuer name
            # (different case and repeated whitespace).
            run_openssl("ca", "-config", str(root_config), "-revoke", str(int_cert))
            alternate_root_cert = root / "alternate-root.pem"
            run_openssl(
                "req", "-x509", "-new", "-key", str(root_key),
                "-out", str(alternate_root_cert), "-subj",
                "/CN=ephemeral  root ca", "-days", "5",
                "-addext", "basicConstraints=critical,CA:TRUE",
                "-addext", "keyUsage=critical,keyCertSign,cRLSign",
                "-addext", "subjectKeyIdentifier=hash",
            )
            alternate_root_config = root / "alternate-root.cnf"
            alternate_root_config.write_text(
                root_config.read_text(encoding="utf-8").replace(
                    str(root_cert), str(alternate_root_cert)
                ),
                encoding="utf-8",
            )
            duplicate_new = root / "duplicate-new-root.crl"
            run_openssl(
                "ca", "-gencrl", "-config", str(alternate_root_config),
                "-out", str(duplicate_new),
            )
            old_issuer = subprocess.run(
                ["openssl", "crl", "-in", str(duplicate_old), "-noout",
                 "-issuer", "-nameopt", "RFC2253"],
                check=True, capture_output=True, text=True, timeout=20,
            ).stdout.strip()
            new_issuer = subprocess.run(
                ["openssl", "crl", "-in", str(duplicate_new), "-noout",
                 "-issuer", "-nameopt", "RFC2253"],
                check=True, capture_output=True, text=True, timeout=20,
            ).stdout.strip()
            self.assertNotEqual(old_issuer, new_issuer)
            current_bundle.write_bytes(
                duplicate_old.read_bytes() + duplicate_new.read_bytes()
                + current_int.read_bytes()
            )
            with self.assertRaisesRegex(
                RegistryHistoryError, "current_tsa_duplicate_crl_issuer"
            ):
                verify_rfc3161_timestamp(
                    data, response_path, root_cert, int_cert,
                    historical_tsa_crl_file=historical_bundle,
                    current_tsa_crl_file=current_bundle,
                    require_tsa_revocation=True,
                    now=datetime.now(timezone.utc),
                )

            # Generate the ordinary current CRL as well; the subsequent
            # single-CRL revocation test must retain its original coverage.
            run_openssl("ca", "-gencrl", "-config", str(root_config), "-out", str(current_root))
            current_bundle.write_bytes(current_root.read_bytes() + current_int.read_bytes())
            with self.assertRaisesRegex(
                RegistryHistoryError,
                "current_tsa_certificate_or_intermediate_revoked_or_crl_invalid",
            ):
                verify_rfc3161_timestamp(
                    data, response_path, root_cert, int_cert,
                    historical_tsa_crl_file=historical_bundle,
                    current_tsa_crl_file=current_bundle,
                    require_tsa_revocation=True,
                    now=datetime.now(timezone.utc),
                )

    def test_rfc3161_rejects_unmatched_trailing_crl_pem_begin_marker(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            tsa = LocalRfc3161TSA(root)
            data = b"malformed trailing CRL PEM marker must be rejected"
            response = tsa.issue(data)
            current_crl = tsa.generate_crl(root / "current.crl")
            malformed_current_crl = root / "malformed-current.crl"
            malformed_current_crl.write_bytes(
                current_crl.read_bytes() + b"\n-----BEGIN X509 CRL-----\n"
            )

            with self.assertRaisesRegex(
                RegistryHistoryError, "current_tsa_crl_invalid"
            ):
                verify_rfc3161_timestamp(
                    data,
                    response,
                    tsa.ca_cert,
                    tsa.tsa_cert,
                    historical_tsa_crl_file=tsa.historical_crl,
                    current_tsa_crl_file=malformed_current_crl,
                    require_tsa_revocation=True,
                    now=datetime.now(timezone.utc),
                )

    def test_rfc3161_rejects_historical_crl_without_next_update(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            tsa = LocalRfc3161TSA(root)
            data = b"historical CRL without nextUpdate must fail closed"
            response = tsa.issue(data)
            historical_crl = self._write_crl_without_next_update(
                tsa, root / "historical-no-next-update.crl"
            )
            current_crl = tsa.generate_crl(root / "current-valid.crl")

            with self.assertRaisesRegex(
                RegistryHistoryError,
                "historical_tsa_crl_validity_window_missing",
            ):
                verify_rfc3161_timestamp(
                    data,
                    response,
                    tsa.ca_cert,
                    tsa.tsa_cert,
                    historical_tsa_crl_file=historical_crl,
                    current_tsa_crl_file=current_crl,
                    require_tsa_revocation=True,
                    now=datetime.now(timezone.utc),
                )

    def test_rfc3161_rejects_current_crl_without_next_update(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            tsa = LocalRfc3161TSA(root)
            data = b"current CRL without nextUpdate must fail closed"
            response = tsa.issue(data)
            current_crl = self._write_crl_without_next_update(
                tsa, root / "current-no-next-update.crl"
            )

            with self.assertRaisesRegex(
                RegistryHistoryError,
                "current_tsa_crl_validity_window_missing",
            ):
                verify_rfc3161_timestamp(
                    data,
                    response,
                    tsa.ca_cert,
                    tsa.tsa_cert,
                    historical_tsa_crl_file=tsa.historical_crl,
                    current_tsa_crl_file=current_crl,
                    require_tsa_revocation=True,
                    now=datetime.now(timezone.utc),
                )

    def test_rfc3161_current_crl_validity_window_boundaries(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            tsa = LocalRfc3161TSA(root)
            data = b"exact timestamped checkpoint bytes"
            response = tsa.issue(data)
            current_crl = tsa.generate_crl(root / "current.crl")

            dates = subprocess.run(
                [
                    "openssl", "crl", "-in", str(current_crl),
                    "-noout", "-lastupdate", "-nextupdate",
                ],
                check=True,
                capture_output=True,
                text=True,
                timeout=20,
            )
            parsed_dates = {
                field: parsedate_to_datetime(value.strip())
                for line in dates.stdout.splitlines()
                if "=" in line
                for field, value in [line.split("=", 1)]
                if field in {"lastUpdate", "nextUpdate"}
            }
            self.assertEqual(set(parsed_dates), {"lastUpdate", "nextUpdate"})
            last_update = parsed_dates["lastUpdate"].astimezone(timezone.utc)
            next_update = parsed_dates["nextUpdate"].astimezone(timezone.utc)

            # lastUpdate is inclusive: a CRL is usable at its exact start time.
            accepted = verify_rfc3161_timestamp(
                data,
                response,
                tsa.ca_cert,
                tsa.tsa_cert,
                historical_tsa_crl_file=tsa.historical_crl,
                current_tsa_crl_file=current_crl,
                require_tsa_revocation=True,
                now=last_update,
            )
            self.assertEqual(accepted["status"], "verified")

            # A correctly signed current CRL must not be used before thisUpdate,
            # even when nextUpdate is still in the future.
            future_start = (
                datetime.now(timezone.utc) + timedelta(minutes=1)
            ).replace(microsecond=0)
            future_current_crl = tsa.generate_crl(
                root / "current-not-yet-valid.crl",
                last_update=future_start.strftime("%y%m%d%H%M%SZ"),
                next_update=(
                    future_start + timedelta(days=1)
                ).strftime("%y%m%d%H%M%SZ"),
            )
            with self.assertRaisesRegex(
                RegistryHistoryError,
                "current_tsa_crl_stale_or_not_yet_valid",
            ):
                verify_rfc3161_timestamp(
                    data,
                    response,
                    tsa.ca_cert,
                    tsa.tsa_cert,
                    historical_tsa_crl_file=tsa.historical_crl,
                    current_tsa_crl_file=future_current_crl,
                    require_tsa_revocation=True,
                    now=future_start - timedelta(seconds=1),
                )

            # nextUpdate is exclusive: the same CRL is stale at that exact instant.
            with self.assertRaisesRegex(
                RegistryHistoryError,
                "current_tsa_crl_stale_or_not_yet_valid",
            ):
                verify_rfc3161_timestamp(
                    data,
                    response,
                    tsa.ca_cert,
                    tsa.tsa_cert,
                    historical_tsa_crl_file=tsa.historical_crl,
                    current_tsa_crl_file=current_crl,
                    require_tsa_revocation=True,
                    now=next_update,
                )

    def test_rfc3161_historical_crl_validity_window_boundaries(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            tsa = LocalRfc3161TSA(root)
            data = b"historical CRL validity boundary checkpoint"
            response = tsa.issue(data)

            timestamp_details = subprocess.run(
                ["openssl", "ts", "-reply", "-in", str(response), "-text"],
                check=True,
                capture_output=True,
                text=True,
                timeout=20,
            )
            timestamp_text = next(
                (
                    line.partition(":")[2].strip()
                    for line in timestamp_details.stdout.splitlines()
                    if line.strip().startswith("Time stamp:")
                ),
                "",
            )
            self.assertTrue(timestamp_text, timestamp_details.stdout)
            generation_time = parsedate_to_datetime(timestamp_text).astimezone(
                timezone.utc
            ).replace(microsecond=0)

            def verify_historical_window(
                name: str, last_update: datetime, next_update: datetime
            ) -> dict[str, str]:
                historical_crl = tsa.generate_crl(
                    root / name,
                    last_update=last_update.strftime("%y%m%d%H%M%SZ"),
                    next_update=next_update.strftime("%y%m%d%H%M%SZ"),
                )
                # The current CRL must be newer than its historical counterpart.
                current_crl = tsa.generate_crl(root / f"current-{name}")
                audit_time = datetime.now(timezone.utc) + timedelta(seconds=2)
                return verify_rfc3161_timestamp(
                    data,
                    response,
                    tsa.ca_cert,
                    tsa.tsa_cert,
                    historical_tsa_crl_file=historical_crl,
                    current_tsa_crl_file=current_crl,
                    require_tsa_revocation=True,
                    now=audit_time,
                )

            # thisUpdate is inclusive: genTime exactly at the start is valid.
            accepted = verify_historical_window(
                "historical-at-this-update.crl",
                generation_time,
                generation_time + timedelta(seconds=60),
            )
            self.assertEqual(accepted["status"], "verified")

            # A CRL issued one second after genTime cannot validate that timestamp.
            with self.assertRaisesRegex(
                RegistryHistoryError,
                "historical_tsa_crl_stale_or_not_yet_valid",
            ):                verify_historical_window(
                    "historical-after-this-update.crl",
                    generation_time + timedelta(seconds=1),
                    generation_time + timedelta(seconds=60),
                )

            # nextUpdate is exclusive: genTime exactly at its end is stale.
            with self.assertRaisesRegex(
                RegistryHistoryError,
                "historical_tsa_crl_stale_or_not_yet_valid",
            ):
                verify_historical_window(
                    "historical-at-next-update.crl",
                    generation_time - timedelta(seconds=60),
                    generation_time,
                )

            # The instant immediately before nextUpdate remains inside the
            # half-open validity window and must still be accepted.
            accepted_before_next_update = verify_historical_window(
                "historical-before-next-update.crl",
                generation_time - timedelta(seconds=60),
                generation_time + timedelta(seconds=1),
            )
            self.assertEqual(accepted_before_next_update["status"], "verified")

    def test_rfc3161_timestamp_end_to_end_with_ephemeral_local_tsa(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            ca_key = root / "ca.key"
            ca_cert = root / "ca.pem"
            tsa_key = root / "tsa.key"
            tsa_csr = root / "tsa.csr"
            tsa_cert = root / "tsa.pem"
            tsa_ext = root / "tsa.ext"
            config = root / "tsa.cnf"
            serial = root / "tsa.srl"
            data_path = root / "statement.json"
            request_path = root / "request.tsq"
            response_path = root / "response.tsr"
            data = b'{"checkpoint":{"event_count":1,"head_sha256":"abc"}}'
            data_path.write_bytes(data)

            def run_openssl(*args: str) -> None:
                completed = subprocess.run(
                    ["openssl", *args], check=False, capture_output=True, text=True, timeout=30
                )
                if completed.returncode != 0:
                    self.fail(
                        f"OpenSSL command failed: {args!r}; "
                        f"stdout={completed.stdout}; stderr={completed.stderr}"
                    )

            run_openssl(
                "req", "-x509", "-newkey", "rsa:2048", "-nodes",
                "-keyout", str(ca_key), "-out", str(ca_cert),
                "-subj", "/CN=HOADF Ephemeral Test Root", "-days", "2",
                "-addext", "basicConstraints=critical,CA:TRUE",
                "-addext", "keyUsage=critical,keyCertSign,cRLSign",
                "-addext", "subjectKeyIdentifier=hash",
            )
            run_openssl(
                "req", "-new", "-newkey", "rsa:2048", "-nodes",
                "-keyout", str(tsa_key), "-out", str(tsa_csr),
                "-subj", "/CN=HOADF Ephemeral Test TSA",
            )
            tsa_ext.write_text(
                "[ v3_tsa ]\n"
                "basicConstraints = critical,CA:FALSE\n"
                "keyUsage = critical,digitalSignature,nonRepudiation\n"
                "extendedKeyUsage = critical,timeStamping\n"
                "subjectKeyIdentifier = hash\n"
                "authorityKeyIdentifier = keyid,issuer\n",
                encoding="utf-8",
            )
            run_openssl(
                "x509", "-req", "-in", str(tsa_csr), "-CA", str(ca_cert),
                "-CAkey", str(ca_key), "-CAcreateserial", "-out", str(tsa_cert),
                "-days", "1", "-sha256", "-extfile", str(tsa_ext), "-extensions", "v3_tsa",
            )
            serial.write_text("01\n", encoding="ascii")
            config.write_text(
                "[ tsa ]\n"
                "default_tsa = tsa_config1\n"
                "[ tsa_config1 ]\n"
                f"serial = {serial}\n"
                "crypto_device = builtin\n"
                f"signer_cert = {tsa_cert}\n"
                f"certs = {ca_cert}\n"
                f"signer_key = {tsa_key}\n"
                "signer_digest = sha256\n"
                "default_policy = 1.2.3.4.1\n"
                "digests = sha256, sha384, sha512\n"
                "accuracy = secs:1\n"
                "ordering = yes\n"
                "tsa_name = yes\n"
                "ess_cert_id_chain = no\n",
                encoding="utf-8",
            )
            run_openssl(
                "ts", "-query", "-data", str(data_path), "-sha256", "-cert",
                "-out", str(request_path),
            )
            run_openssl(
                "ts", "-reply", "-config", str(config), "-queryfile",
                str(request_path), "-out", str(response_path),
            )
            report = verify_rfc3161_timestamp(
                data, response_path, ca_cert, tsa_cert
            )
            self.assertEqual(report["status"], "verified")
            self.assertTrue(report["gen_time"].endswith("+00:00"))

    def test_rfc3161_rejects_tsa_certificate_without_timestamping_eku(self) -> None:
        invalid_eku_cases = (
            ("wrong EKU", "critical,codeSigning"),
            ("missing EKU", None),
            ("non-critical timestamping EKU", "timeStamping"),
            ("timestamping plus unrelated EKU", "critical,timeStamping,codeSigning"),
        )
        for label, tsa_eku in invalid_eku_cases:
            with self.subTest(case=label), tempfile.TemporaryDirectory() as temp_dir:
                tsa = LocalRfc3161TSA(Path(temp_dir), tsa_eku=tsa_eku)
                result = subprocess.run(
                    [
                        "openssl", "verify", "-purpose", "timestampsign",
                        "-CAfile", str(tsa.ca_cert), str(tsa.tsa_cert),
                    ],
                    check=False,
                    capture_output=True,
                    text=True,
                    timeout=20,
                )
                self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_rfc3161_end_to_end_rejects_non_compliant_tsa_eku(self) -> None:
        invalid_eku_cases = (
            ("wrong EKU", "critical,codeSigning"),
            ("missing EKU", None),
            ("non-critical timestamping EKU", "timeStamping"),
            ("timestamping plus unrelated EKU", "critical,timeStamping,codeSigning"),
        )
        for label, tsa_eku in invalid_eku_cases:
            with self.subTest(case=label), tempfile.TemporaryDirectory() as temp_dir:
                root = Path(temp_dir)
                tsa = LocalRfc3161TSA(root)
                data = b"end-to-end TSA EKU policy test"
                alternate_certificate = tsa.create_alternate_tsa_certificate(tsa_eku)
                response = tsa.issue(data)
                tsa.replace_embedded_tsa_certificate(response, alternate_certificate)

                with self.assertRaisesRegex(
                    RegistryHistoryError,
                    "rfc3161_signature_or_trust_verification_failed",
                ):
                    verify_rfc3161_timestamp(data, response, tsa.ca_cert)

    def test_rfc3161_rejects_unpaired_aki_authority_issuer_and_serial(self) -> None:
        def encode_length(length: int) -> bytes:
            if length < 0x80:
                return bytes([length])
            encoded = length.to_bytes((length.bit_length() + 7) // 8, "big")
            return bytes([0x80 | len(encoded)]) + encoded

        def encode_tlv(tag: int, value: bytes) -> bytes:
            return bytes([tag]) + encode_length(len(value)) + value

        malformed_cases = ("issuer_without_serial", "serial_without_issuer")
        for case in malformed_cases:
            with self.subTest(case=case), tempfile.TemporaryDirectory() as temp_dir:
                root = Path(temp_dir)
                tsa = LocalRfc3161TSA(root)
                ca_private_key = serialization.load_pem_private_key(
                    tsa.ca_key.read_bytes(), password=None
                )
                ca_certificate = x509.load_pem_x509_certificate(
                    tsa.ca_cert.read_bytes()
                )
                original = x509.load_pem_x509_certificate(tsa.tsa_cert.read_bytes())
                if case == "issuer_without_serial":
                    # GeneralNames [1] contains a directoryName [4] holding
                    # the actual issuer DN, not an unrelated DNS GeneralName.
                    malformed_aki_der = encode_tlv(
                        0x30,
                        encode_tlv(
                            0xA1,
                            encode_tlv(0xA4, original.issuer.public_bytes()),
                        ),
                    )
                else:
                    # Use the actual issuer certificate serial. This isolates
                    # the missing authorityCertIssuer field from a serial mismatch.
                    issuer_serial = ca_certificate.serial_number
                    serial_bytes = issuer_serial.to_bytes(
                        max(1, (issuer_serial.bit_length() + 7) // 8), "big"
                    )
                    if serial_bytes[0] & 0x80:
                        serial_bytes = b"\x00" + serial_bytes
                    malformed_aki_der = encode_tlv(
                        0x30, encode_tlv(0x82, serial_bytes)
                    )
                builder = (
                    x509.CertificateBuilder()
                    .subject_name(original.subject)
                    .issuer_name(original.issuer)
                    .public_key(original.public_key())
                    .serial_number(original.serial_number)
                    .not_valid_before(original.not_valid_before_utc)
                    .not_valid_after(original.not_valid_after_utc)
                )
                for extension in original.extensions:
                    if extension.oid.dotted_string != "2.5.29.35":
                        builder = builder.add_extension(
                            extension.value, critical=extension.critical
                        )
                malformed_aki = x509.UnrecognizedExtension(
                    ObjectIdentifier("2.5.29.35"), malformed_aki_der
                )
                malformed_certificate = (
                    builder.add_extension(malformed_aki, critical=False)
                    .sign(ca_private_key, hashes.SHA256())
                )
                tsa.tsa_cert.write_bytes(
                    malformed_certificate.public_bytes(serialization.Encoding.PEM)
                )

                # Both CRLs must be created before issuing the token so their
                # thisUpdate cannot fall after the token's genTime.
                historical_crl = tsa.generate_crl(root / "historical-malformed-aki.crl")
                current_crl = tsa.generate_crl(root / "current-malformed-aki.crl")
                data = f"reject malformed AKI pair: {case}".encode("ascii")
                response = tsa.issue(data)
                trust_verification_results = []
                path_validation_results = []
                crl_verification_results = []
                real_run = trust_registry_history._run_bounded_process

                def capture_trust_verification(command, *args, **kwargs):
                    result = real_run(command, *args, **kwargs)
                    if command[:2] == ["openssl", "verify"] and "-show_chain" in command:
                        path_validation_results.append(result)
                    if command[:3] == ["openssl", "ts", "-verify"]:
                        trust_verification_results.append(result)
                    if (
                        command[:2] == ["openssl", "verify"]
                        and "-CRLfile" in command
                    ):
                        crl_verification_results.append(result)
                    return result

                with patch(
                    "trust_registry_history._run_bounded_process",
                    side_effect=capture_trust_verification,
                ):
                    with self.assertRaisesRegex(
                        RegistryHistoryError,
                        "tsa_certificate_aki_issuer_serial_unpaired",
                    ):
                        verify_rfc3161_timestamp(
                            data,
                            response,
                            tsa.ca_cert,
                            historical_tsa_crl_file=historical_crl,
                            current_tsa_crl_file=current_crl,
                            require_tsa_revocation=True,
                            now=datetime.now(timezone.utc),
                        )

                self.assertTrue(
                    path_validation_results,
                    "OpenSSL certificate path validation was not reached",
                )
                self.assertEqual(
                    path_validation_results[0].returncode,
                    0,
                    "OpenSSL should accept this malformed pair before the application guard",
                )
                self.assertEqual(
                    len(trust_verification_results),
                    1,
                    "the RFC 3161 token signature/trust check should run exactly once",
                )
                self.assertEqual(
                    trust_verification_results[0].returncode,
                    0,
                    "the validly signed timestamp token should pass before the AKI guard",
                )
                self.assertFalse(
                    crl_verification_results,
                    "malformed certificate AKI must be rejected before CRL verification",
                )

    def _assert_malformed_certificate_aki_rejected(self, case: str) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            tsa = LocalRfc3161TSA(root)
            ca_private_key = serialization.load_pem_private_key(
                tsa.ca_key.read_bytes(), password=None
            )
            ca_certificate = x509.load_pem_x509_certificate(tsa.ca_cert.read_bytes())
            original = x509.load_pem_x509_certificate(tsa.tsa_cert.read_bytes())

            def encode_tlv(tag: int, value: bytes) -> bytes:
                if len(value) < 0x80:
                    length = bytes([len(value)])
                else:
                    encoded = len(value).to_bytes((len(value).bit_length() + 7) // 8, "big")
                    length = bytes([0x80 | len(encoded)]) + encoded
                return bytes([tag]) + length + value

            def read_tlv(data: bytes, offset: int) -> tuple[int, int, int]:
                if offset < 0 or offset + 2 > len(data):
                    raise AssertionError("truncated DER TLV")
                tag = data[offset]
                first_length = data[offset + 1]
                cursor = offset + 2
                if first_length < 0x80:
                    length = first_length
                else:
                    length_octets = first_length & 0x7F
                    if length_octets == 0 or cursor + length_octets > len(data):
                        raise AssertionError("invalid DER length")
                    length = int.from_bytes(data[cursor:cursor + length_octets], "big")
                    cursor += length_octets
                end = cursor + length
                if end > len(data):
                    raise AssertionError("DER value exceeds input")
                return tag, cursor, end

            if case == "malformed_der":
                builder = (
                    x509.CertificateBuilder()
                    .subject_name(original.subject)
                    .issuer_name(original.issuer)
                    .public_key(original.public_key())
                    .serial_number(original.serial_number)
                    .not_valid_before(original.not_valid_before_utc)
                    .not_valid_after(original.not_valid_after_utc)
                )
                for extension in original.extensions:
                    if extension.oid.dotted_string != "2.5.29.35":
                        builder = builder.add_extension(
                            extension.value, critical=extension.critical
                        )
                malformed_certificate = (
                    builder.add_extension(
                        x509.UnrecognizedExtension(
                            ObjectIdentifier("2.5.29.35"), b"\x30\x03\x82\x01"
                        ),
                        critical=False,
                    )
                    .sign(ca_private_key, hashes.SHA256())
                )
                certificate_der = malformed_certificate.public_bytes(
                    serialization.Encoding.DER
                )
            elif case == "duplicate_extension":
                original_der = original.public_bytes(serialization.Encoding.DER)
                outer_tag, outer_content, outer_end = read_tlv(original_der, 0)
                self.assertEqual(outer_tag, 0x30)
                self.assertEqual(outer_end, len(original_der))
                tbs_tag, tbs_content, tbs_end = read_tlv(original_der, outer_content)
                self.assertEqual(tbs_tag, 0x30)
                tbs_fields: list[bytes] = []
                cursor = tbs_content
                replaced_extensions = False
                while cursor < tbs_end:
                    field_tag, field_content, field_end = read_tlv(original_der, cursor)
                    raw_field = original_der[cursor:field_end]
                    if field_tag == 0xA3:
                        ext_tag, ext_content, ext_end = read_tlv(original_der, field_content)
                        self.assertEqual(ext_tag, 0x30)
                        self.assertEqual(ext_end, field_end)
                        extension_values: list[bytes] = []
                        ext_cursor = ext_content
                        aki_extension: bytes | None = None
                        while ext_cursor < ext_end:
                            _, _, item_end = read_tlv(original_der, ext_cursor)
                            item = original_der[ext_cursor:item_end]
                            item_tag, item_content, _ = read_tlv(item, 0)
                            self.assertEqual(item_tag, 0x30)
                            oid_tag, _, oid_end = read_tlv(item, item_content)
                            if oid_tag == 0x06 and item[item_content:oid_end] == bytes.fromhex("0603551d23"):
                                aki_extension = item
                            extension_values.append(item)
                            ext_cursor = item_end
                        if aki_extension is None:
                            raise AssertionError("original TSA certificate has no AKI")
                        extension_values.append(aki_extension)
                        new_extension_sequence = encode_tlv(0x30, b"".join(extension_values))
                        raw_field = encode_tlv(0xA3, new_extension_sequence)
                        replaced_extensions = True
                    tbs_fields.append(raw_field)
                    cursor = field_end
                self.assertTrue(replaced_extensions, "TBSCertificate has no extensions")
                new_tbs = encode_tlv(0x30, b"".join(tbs_fields))
                signature_algorithm_start = tbs_end
                signature_algorithm_tag, _, signature_algorithm_end = read_tlv(
                    original_der, signature_algorithm_start
                )
                self.assertEqual(signature_algorithm_tag, 0x30)
                signature_algorithm = original_der[
                    signature_algorithm_start:signature_algorithm_end
                ]
                signature = ca_private_key.sign(
                    new_tbs, padding.PKCS1v15(), hashes.SHA256()
                )
                signature_bit_string = encode_tlv(0x03, b"\x00" + signature)
                certificate_der = encode_tlv(
                    0x30, new_tbs + signature_algorithm + signature_bit_string
                )
            else:
                raise AssertionError(f"unknown malformed AKI case: {case}")

            # Prove the certificate signature is valid so OpenSSL's rejection
            # is attributable to its malformed/duplicate AKI extension.
            outer_tag, outer_content, _ = read_tlv(certificate_der, 0)
            self.assertEqual(outer_tag, 0x30)
            tbs_tag, _, tbs_end = read_tlv(certificate_der, outer_content)
            self.assertEqual(tbs_tag, 0x30)
            signature_algorithm_tag, _, signature_algorithm_end = read_tlv(
                certificate_der, tbs_end
            )
            self.assertEqual(signature_algorithm_tag, 0x30)
            signature_tag, signature_content, signature_end = read_tlv(
                certificate_der, signature_algorithm_end
            )
            self.assertEqual(signature_tag, 0x03)
            self.assertEqual(signature_end, len(certificate_der))
            self.assertEqual(certificate_der[signature_content], 0)
            ca_certificate.public_key().verify(
                certificate_der[signature_content + 1:signature_end],
                certificate_der[outer_content:tbs_end],
                padding.PKCS1v15(),
                hashes.SHA256(),
            )

            certificate_pem = (
                b"-----BEGIN CERTIFICATE-----\n"
                + base64.encodebytes(certificate_der)
                + b"-----END CERTIFICATE-----\n"
            )
            tsa.tsa_cert.write_bytes(certificate_pem)
            now = datetime.now(timezone.utc)
            result = subprocess.run(
                [
                    "openssl", "verify", "-show_chain", "-nameopt", "RFC2253",
                    "-CAfile", str(tsa.ca_cert), "-purpose", "timestampsign",
                    "-policy_check", "-attime", str(int(now.timestamp())),
                    str(tsa.tsa_cert),
                ],
                check=False,
                capture_output=True,
                text=True,
                timeout=20,
            )
            self.assertNotEqual(
                result.returncode,
                0,
                f"OpenSSL accepted {case} AKI certificate:\n{result.stdout}\n{result.stderr}",
            )
            self.assertTrue(
                result.stderr.strip() or result.stdout.strip(),
                "OpenSSL rejected the certificate without a diagnostic",
            )

    def test_rfc3161_rejects_malformed_der_certificate_aki(self) -> None:
        self._assert_malformed_certificate_aki_rejected("malformed_der")

    def test_rfc3161_rejects_duplicate_certificate_aki_extension(self) -> None:
        self._assert_malformed_certificate_aki_rejected("duplicate_extension")

    def test_rfc3161_resolves_one_octet_aki_ski_with_same_dn_trust_anchors(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            tsa = LocalRfc3161TSA(root)
            trust_bundle, historical_crls, current_crls = (
                tsa.configure_one_octet_key_identifiers()
            )
            data = b"one-octet AKI/SKI must disambiguate same-DN trust anchors"
            response = tsa.issue(data)

            # Prove this well-formed chain is accepted by the exact
            # OpenSSL path resolver used by the application before exercising
            # the application's AKI -> SKI identity matching.
            path_check = subprocess.run(
                [
                    "openssl", "verify", "-show_chain", "-nameopt", "RFC2253",
                    "-CAfile", str(trust_bundle),
                    "-untrusted", str(tsa.tsa_cert),
                    "-purpose", "timestampsign", "-policy_check",
                    "-attime", str(int(datetime.now(timezone.utc).timestamp())),
                    str(tsa.tsa_cert),
                ],
                check=False,
                capture_output=True,
                text=True,
                timeout=20,
            )
            self.assertEqual(
                path_check.returncode, 0,
                path_check.stdout + path_check.stderr,
            )

            report = verify_rfc3161_timestamp(
                data,
                response,
                trust_bundle,
                historical_tsa_crl_file=historical_crls,
                current_tsa_crl_file=current_crls,
                require_tsa_revocation=True,
                now=datetime.now(timezone.utc),
            )
            self.assertEqual(report["status"], "verified")
            self.assertEqual(
                report["tsa_revocation"],
                "historical_and_current_crl_verified_for_tsa_and_intermediates",
            )

    def test_rfc3161_rejects_dns_only_aki_with_same_dn_and_serial_trust_anchors(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            tsa = LocalRfc3161TSA(root)
            trust_bundle, historical_crls, current_crls = (
                tsa.configure_one_octet_key_identifiers(
                    competing_root_same_serial=True,
                    tsa_aki_dns_only=True,
                )
            )
            data = (
                b"DNS-only AKI and colliding issuer serial must not select a root "
                b"by bundle order"
            )
            response = tsa.issue(data)

            # The AKI has authorityCertIssuer=DNS and the matching serial, but
            # no keyIdentifier. OpenSSL accepts the real issuer when it is
            # listed first; reversing the same-DN/same-serial roots makes
            # OpenSSL select the other key and reject the child signature.
            path_command = [
                "openssl", "verify", "-show_chain", "-nameopt", "RFC2253",
                "-CAfile", str(trust_bundle),
                "-untrusted", str(tsa.tsa_cert),
                "-purpose", "timestampsign", "-policy_check",
                "-attime", str(int(datetime.now(timezone.utc).timestamp())),
                str(tsa.tsa_cert),
            ]
            path_check = subprocess.run(
                path_command,
                check=False,
                capture_output=True,
                text=True,
                timeout=20,
            )
            self.assertEqual(
                path_check.returncode, 0,
                path_check.stdout + path_check.stderr,
            )

            reverse_bundle = root / "reverse-trust-bundle.pem"
            reverse_bundle.write_bytes(
                (root / "competing-root.pem").read_bytes()
                + b"\n"
                + tsa.ca_cert.read_bytes()
            )
            reverse_command = path_command.copy()
            reverse_command[reverse_command.index(str(trust_bundle))] = str(reverse_bundle)
            reverse_check = subprocess.run(
                reverse_command,
                check=False,
                capture_output=True,
                text=True,
                timeout=20,
            )
            self.assertNotEqual(
                reverse_check.returncode, 0,
                "OpenSSL unexpectedly accepted the colliding issuer path with "
                "the competing CA first",
            )

            # The application must not inherit OpenSSL's order-dependent
            # issuer choice: without AKI keyIdentifier, both trusted roots
            # match the path Subject DN, so local resolution must fail closed.
            with self.assertRaisesRegex(
                RegistryHistoryError,
                "rfc3161_signer_chain_resolution_failed",
            ):
                verify_rfc3161_timestamp(
                    data,
                    response,
                    trust_bundle,
                    historical_tsa_crl_file=historical_crls,
                    current_tsa_crl_file=current_crls,
                    require_tsa_revocation=True,
                    now=datetime.now(timezone.utc),
                )

    def test_rfc3161_rejects_same_dn_trust_anchor_ambiguity_without_tsa_aki(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            tsa = LocalRfc3161TSA(root)
            trust_bundle, historical_crls, current_crls = (
                tsa.configure_one_octet_key_identifiers(include_tsa_aki=False)
            )
            data = b"missing TSA AKI must not permit ambiguous same-DN issuer selection"
            response = tsa.issue(data)

            # The certificate signature lets OpenSSL build the valid path to
            # root A even though both trusted roots have the same Subject DN.
            # The application has no AKI -> SKI link to identify that root,
            # so it must reject the ambiguous local resolution rather than
            # selecting a trust anchor by DN alone.
            path_check = subprocess.run(
                [
                    "openssl", "verify", "-show_chain", "-nameopt", "RFC2253",
                    "-CAfile", str(trust_bundle),
                    "-untrusted", str(tsa.tsa_cert),
                    "-purpose", "timestampsign", "-policy_check",
                    "-attime", str(int(datetime.now(timezone.utc).timestamp())),
                    str(tsa.tsa_cert),
                ],
                check=False,
                capture_output=True,
                text=True,
                timeout=20,
            )
            self.assertEqual(
                path_check.returncode, 0,
                path_check.stdout + path_check.stderr,
            )

            with self.assertRaisesRegex(
                RegistryHistoryError,
                "rfc3161_signer_chain_resolution_failed",
            ):
                verify_rfc3161_timestamp(
                    data,
                    response,
                    trust_bundle,
                    historical_tsa_crl_file=historical_crls,
                    current_tsa_crl_file=current_crls,
                    require_tsa_revocation=True,
                    now=datetime.now(timezone.utc),
                )

    def test_rfc3161_revocation_ignores_same_name_different_key_cms_certificate(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            tsa = LocalRfc3161TSA(root)
            unrelated = tsa.create_unrelated_tsa_certificate()
            tsa.revoke_certificate(unrelated)
            tsa.config.write_text(
                tsa.config.read_text(encoding="utf-8").replace(
                    f"certs = {tsa.ca_cert}", f"certs = {unrelated}"
                ),
                encoding="utf-8",
            )
            data = b"same subject and issuer do not identify a certificate"
            response = tsa.issue(data)
            current_crl = tsa.generate_crl(root / "current.crl")
            report = verify_rfc3161_timestamp(
                data, response, tsa.ca_cert,
                historical_tsa_crl_file=tsa.historical_crl,
                current_tsa_crl_file=current_crl,
                require_tsa_revocation=True,
                now=datetime.now(timezone.utc),
            )
            self.assertEqual(report["status"], "verified")

    def test_rfc3161_enforces_intermediate_policy_constraints(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            tsa = LocalRfc3161TSA(root)
            intermediate = tsa.issue_intermediate_ca(
                name="policy-constrained-intermediate",
                policy_constraints="requireExplicitPolicy:0",
            )
            tsa.configure_tsa_through_intermediate(
                intermediate,
                san="DNS:tsa.trusted.example",
            )
            data = b"policy constraints require explicit certificate policies"
            response = tsa.issue(data)

            with self.assertRaisesRegex(
                RegistryHistoryError,
                "rfc3161_signature_or_trust_verification_failed",
            ):
                verify_rfc3161_timestamp(
                    data,
                    response,
                    tsa.ca_cert,
                    untrusted_chain_file=intermediate,
                )

    def test_rfc3161_rejects_tsa_certificate_outside_intermediate_name_constraints(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            tsa = LocalRfc3161TSA(root)
            intermediate = tsa.issue_intermediate_ca(
                name="name-constrained-intermediate",
                name_constraints="permitted;DNS:.trusted.example",
            )
            tsa.configure_tsa_through_intermediate(
                intermediate,
                san="DNS:evil.example",
            )
            data = b"name constraints must apply to TSA signer SAN values"
            response = tsa.issue(data)

            with self.assertRaisesRegex(
                RegistryHistoryError,
                "rfc3161_signature_or_trust_verification_failed",
            ):
                verify_rfc3161_timestamp(
                    data,
                    response,
                    tsa.ca_cert,
                    untrusted_chain_file=intermediate,
                )

    def test_rfc3161_timestamp_requires_valid_response_and_trusted_ca(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            response = root / "response.tsr"
            ca_file = root / "trusted-ca.pem"
            response.write_bytes(b"synthetic timestamp response")
            ca_file.write_text("synthetic trusted CA", encoding="utf-8")
            details = subprocess.CompletedProcess(
                args=["openssl"], returncode=0,
                stdout="Time Stamp: Nov 28 11:22:33 2026 GMT", stderr=""
            )
            verified = subprocess.CompletedProcess(
                args=["openssl"], returncode=0, stdout="Verification: OK", stderr=""
            )
            with patch("trust_registry_history._run_bounded_process", side_effect=[details, verified]) as run:
                report = verify_rfc3161_timestamp(b"exact signed statement", response, ca_file)
            self.assertEqual(report["status"], "verified")
            self.assertEqual(report["gen_time"], "2026-11-28T11:22:33+00:00")
            self.assertEqual(run.call_count, 2)
            verification_command = run.call_args_list[1].args[0]
            self.assertIn("-CAfile", verification_command)
            self.assertIn("-purpose", verification_command)
            self.assertEqual(
                verification_command[verification_command.index("-purpose") + 1],
                "timestampsign",
            )
            self.assertIn("-attime", verification_command)

    def test_rfc3161_timestamp_rejects_generation_time_in_the_future(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            response = root / "response.tsr"
            ca_file = root / "trusted-ca.pem"
            response.write_bytes(b"synthetic timestamp response")
            ca_file.write_text("synthetic trusted CA", encoding="utf-8")
            details = subprocess.CompletedProcess(
                args=["openssl"], returncode=0,
                stdout="Time Stamp: Nov 29 11:22:33 2026 GMT", stderr=""
            )
            with patch(
                "trust_registry_history._run_bounded_process", return_value=details
            ) as run:
                with self.assertRaisesRegex(
                    RegistryHistoryError, "rfc3161_generation_time_in_future"
                ):
                    verify_rfc3161_timestamp(
                        b"exact signed statement", response, ca_file,
                        now=datetime(2026, 11, 28, 12, 0, tzinfo=timezone.utc),
                    )
            self.assertEqual(run.call_count, 1)

    def test_history_anchor_accepts_fractional_anchor_time_with_same_second_tsa_time(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            records, anchor, public_key = self._signed_anchor(
                root, anchored_at="2026-11-28T12:00:00.900000Z"
            )
            response = root / "response.tsr"
            ca_file = root / "trusted-ca.pem"
            response.write_bytes(b"synthetic timestamp response")
            ca_file.write_text("synthetic trusted CA", encoding="utf-8")
            with patch(
                "trust_registry_history.verify_rfc3161_timestamp",                return_value={
                    "status": "verified",
                    "gen_time": "2026-11-28T12:00:00+00:00",
                    "verification": "openssl_ts_verify_with_host_supplied_ca",
                },
            ):
                report = verify_history_anchor(
                    records, anchor, public_key, "external-anchor-2026", "security-key-lifecycle",
                    timestamp_response=response, timestamp_ca_file=ca_file,
                )
            self.assertEqual(report["status"], "signed_checkpoint_verified")

    def test_history_anchor_rejects_tsa_time_before_signed_anchor_time(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            records, anchor, public_key = self._signed_anchor(root)
            response = root / "response.tsr"
            ca_file = root / "trusted-ca.pem"
            response.write_bytes(b"synthetic timestamp response")
            ca_file.write_text("synthetic trusted CA", encoding="utf-8")
            with patch(
                "trust_registry_history.verify_rfc3161_timestamp",
                return_value={
                    "status": "verified",
                    "gen_time": "2026-11-28T11:59:59+00:00",
                    "verification": "openssl_ts_verify_with_host_supplied_ca",
                },
            ):
                with self.assertRaisesRegex(
                    RegistryHistoryError,
                    "history_anchor_anchored_at_after_tsa_gen_time",
                ):
                    verify_history_anchor(
                        records, anchor, public_key, "external-anchor-2026", "security-key-lifecycle",
                        timestamp_response=response, timestamp_ca_file=ca_file,
                    )

    def test_rfc3161_timestamp_rejects_untrusted_or_invalid_response(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            response = root / "response.tsr"
            ca_file = root / "trusted-ca.pem"
            response.write_bytes(b"synthetic timestamp response")
            ca_file.write_text("synthetic trusted CA", encoding="utf-8")
            failed = subprocess.CompletedProcess(
                args=["openssl"], returncode=1, stdout="", stderr="verification failure"
            )
            with patch("trust_registry_history._run_bounded_process", return_value=failed):
                with self.assertRaisesRegex(
                    RegistryHistoryError, "rfc3161_response_parse_failed"
                ):
                    verify_rfc3161_timestamp(b"exact signed statement", response, ca_file)

    def test_history_anchor_requires_timestamp_response_and_ca_together(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            records, anchor, public_key = self._signed_anchor(Path(temp_dir))
            with self.assertRaisesRegex(
                RegistryHistoryError, "timestamp_response_and_ca_must_be_supplied_together"
            ):
                verify_history_anchor(
                    records, anchor, public_key, "external-anchor-2026", "security-key-lifecycle",
                    timestamp_response=Path(temp_dir) / "missing.tsr",
                )

    def test_valid_add_and_retirement_chain_passes_checkpoint(self) -> None:
        records, checkpoint = self.chain()
        report = verify_registry_history(records, checkpoint)
        self.assertEqual(report["status"], "verified")
        self.assertEqual(report["event_count"], 2)
        self.assertEqual(report["key_lifecycle"]["signing-key-2026"], "retired")

    def test_modified_event_is_detected(self) -> None:
        records, checkpoint = self.chain()
        changed = copy.deepcopy(records)
        changed[1]["event"]["effective_at"] = "2026-06-02T12:00:00Z"
        with self.assertRaisesRegex(RegistryHistoryError, "history_event_hash_mismatch"):
            verify_registry_history(changed, checkpoint)

    def test_reordered_events_are_rejected(self) -> None:
        records, checkpoint = self.chain()
        with self.assertRaisesRegex(RegistryHistoryError, "history_sequence_mismatch"):
            verify_registry_history(list(reversed(records)), checkpoint)

    def test_boolean_sequence_is_rejected_even_with_recomputed_hash(self) -> None:
        records, checkpoint = self.chain()
        records[0]["sequence"] = True
        body = {
            "sequence": True,
            "previous_event_sha256": records[0]["previous_event_sha256"],
            "event": records[0]["event"],
        }
        records[0]["event_sha256"] = trust_registry_history.sha256_bytes(
            trust_registry_history.canonical_json_bytes(body)
        )
        checkpoint = build_history_checkpoint(records)
        with self.assertRaisesRegex(RegistryHistoryError, "history_sequence_mismatch"):
            verify_registry_history(records, checkpoint)

    def test_effective_times_cannot_move_backwards_in_history(self) -> None:
        first = build_history_record(
            {**self.event("evt-1", "key_added"), "effective_at": "2026-06-02T12:00:00Z"},
            1,
        )
        second = build_history_record(
            {**self.event("evt-2", "key_retired"), "effective_at": "2026-06-01T12:00:00Z"},
            2,
            first["event_sha256"],
        )
        records = [first, second]
        with self.assertRaisesRegex(
            RegistryHistoryError, "history_effective_at_order_mismatch"
        ):
            verify_registry_history(records, build_history_checkpoint(records))

    def test_truncated_history_is_detected_by_external_checkpoint(self) -> None:
        records, checkpoint = self.chain()
        with self.assertRaisesRegex(
            RegistryHistoryError, "history_event_count_checkpoint_mismatch"
        ):
            verify_registry_history(records[:1], checkpoint)

    def test_changed_checkpoint_head_is_rejected(self) -> None:
        records, checkpoint = self.chain()
        bad = {**checkpoint, "head_sha256": "0" * 64}
        with self.assertRaisesRegex(
            RegistryHistoryError, "history_head_checkpoint_mismatch"
        ):
            verify_registry_history(records, bad)

    def test_wrong_previous_hash_is_rejected(self) -> None:
        first = build_history_record(self.event("evt-1", "key_added"), 1)
        second = build_history_record(
            self.event("evt-2", "key_retired"), 2, "f" * 64
        )
        records = [first, second]
        with self.assertRaisesRegex(
            RegistryHistoryError, "history_previous_hash_mismatch"
        ):
            verify_registry_history(records, build_history_checkpoint(records))

    def test_retirement_requires_prior_key_registration(self) -> None:
        record = build_history_record(self.event("evt-1", "key_retired"), 1)
        records = [record]
        with self.assertRaisesRegex(
            RegistryHistoryError, "key_retired_without_active_key"
        ):
            verify_registry_history(records, build_history_checkpoint(records))

    def test_revocation_after_retirement_is_terminal(self) -> None:
        first = build_history_record(self.event("evt-1", "key_added"), 1)
        second = build_history_record(
            self.event("evt-2", "key_retired"), 2, first["event_sha256"]
        )
        third = build_history_record(
            self.event("evt-3", "key_revoked", reason="suspected compromise"),
            3,
            second["event_sha256"],
        )
        report = verify_registry_history(
            [first, second, third],
            build_history_checkpoint([first, second, third]),
        )
        self.assertEqual(report["key_lifecycle"]["signing-key-2026"], "revoked")

    def test_duplicate_event_id_is_rejected(self) -> None:
        first = build_history_record(self.event("same-id", "key_added"), 1)
        second = build_history_record(
            self.event("same-id", "key_retired"), 2, first["event_sha256"]
        )
        records = [first, second]
        with self.assertRaisesRegex(RegistryHistoryError, "duplicate_history_event_id"):
            verify_registry_history(records, build_history_checkpoint(records))

    def test_rotation_event_requires_replacement_and_reason(self) -> None:
        event = self.event("evt-rotation", "key_rotated", replacement_key_id="next-key", reason="planned rotation")
        record = build_history_record(event, 1)
        with self.assertRaisesRegex(
            RegistryHistoryError, "key_rotated_without_active_key"
        ):
            verify_registry_history([record], build_history_checkpoint([record]))

    def test_event_fields_are_exact_for_each_action(self) -> None:
        invalid_events = [
            self.event("add-with-reason", "key_added", reason="not allowed"),
            self.event("retire-with-replacement", "key_retired", replacement_key_id="next-key"),
            self.event(
                "revoke-with-replacement", "key_revoked",
                reason="compromised", replacement_key_id="next-key",
            ),
            self.event(
                "rotate-without-reason", "key_rotated",
                replacement_key_id="next-key",
            ),
            self.event(
                "rotate-with-extra", "key_rotated",
                replacement_key_id="next-key", reason="planned", extra="unexpected",
            ),
        ]
        for event in invalid_events:
            with self.subTest(action=event["action"], event=event["event_id"]):
                with self.assertRaisesRegex(
                    RegistryHistoryError, "invalid_history_event_fields"
                ):
                    build_history_record(event, 1)

    def test_unknown_history_action_is_rejected_before_field_validation(self) -> None:
        event = self.event("unknown-action", "key_imported")
        with self.assertRaisesRegex(RegistryHistoryError, "invalid_history_action"):
            build_history_record(event, 1)

    def test_first_record_requires_genesis_hash(self) -> None:
        with self.assertRaisesRegex(
            RegistryHistoryError, "first_event_must_use_genesis_hash"
        ):
            build_history_record(self.event("evt-1", "key_added"), 1, "1" * 64)

    def test_empty_history_uses_genesis_checkpoint(self) -> None:
        checkpoint = build_history_checkpoint([])
        self.assertEqual(checkpoint["head_sha256"], GENESIS_HASH)
        report = verify_registry_history([], checkpoint)
        self.assertEqual(report["status"], "verified")


    def test_registry_snapshot_digest_is_canonical(self) -> None:
        first = {"registry_version": "1.0", "keys": []}
        second = {"keys": [], "registry_version": "1.0"}
        self.assertEqual(registry_snapshot_sha256(first), registry_snapshot_sha256(second))


    def test_rotation_atomically_retires_old_key_and_activates_replacement(self) -> None:
        first = build_history_record(
            self.event("old-key-added", "key_added", key_id="old-key"), 1
        )
        rotation = build_history_record(
            self.event(
                "old-key-rotated",
                "key_rotated",
                key_id="old-key",
                replacement_key_id="new-key",
                reason="planned key rotation",
            ),
            2,
            first["event_sha256"],
        )
        records = [first, rotation]
        report = verify_registry_history(records, build_history_checkpoint(records))
        self.assertEqual(report["key_lifecycle"]["old-key"], "retired")
        self.assertEqual(report["key_lifecycle"]["new-key"], "active")

    def test_replacement_key_cannot_be_activated_twice(self) -> None:
        first = build_history_record(
            self.event("old-key-added", "key_added", key_id="old-key"), 1
        )
        rotation = build_history_record(
            self.event(
                "old-key-rotated",
                "key_rotated",
                key_id="old-key",
                replacement_key_id="new-key",
                reason="planned key rotation",
            ),
            2,
            first["event_sha256"],
        )
        duplicate = build_history_record(
            self.event("new-key-added-again", "key_added", key_id="new-key"),
            3,
            rotation["event_sha256"],
        )
        records = [first, rotation, duplicate]
        with self.assertRaisesRegex(
            RegistryHistoryError, "key_added_after_existing_lifecycle"
        ):
            verify_registry_history(records, build_history_checkpoint(records))


    def test_strict_history_rejects_missing_initial_key_fingerprint(self) -> None:
        snapshot = {
            "registry_version": "1.0",
            "keys": [{"key_id": "first-key", "status": "active"}],
        }
        event = {
            "event_id": "add-first", "action": "key_added", "key_id": "first-key",
            "effective_at": "2026-06-01T12:00:00Z",
            "registry_sha256": registry_snapshot_sha256(snapshot),
        }
        record = build_history_record(event, 1)
        with self.assertRaisesRegex(
            RegistryHistoryError, "historical_registry_key_fingerprint_invalid"
        ):
            verify_registry_history(
                [record], build_history_checkpoint([record]),
                {event["registry_sha256"]: snapshot},
            )

    def test_strict_history_rejects_malformed_fingerprint_on_later_key_added(self) -> None:
        first = {
            "registry_version": "1.0",
            "keys": [{
                "key_id": "first-key", "status": "active",
                "public_key_sha256": "1" * 64,
            }],
        }
        second = {
            "registry_version": "1.0",
            "keys": [
                {
                    "key_id": "first-key", "status": "active",
                    "public_key_sha256": "1" * 64,
                },
                {
                    "key_id": "second-key", "status": "active",
                    "public_key_sha256": "not-a-sha256",
                },
            ],
        }
        events = [
            {
                "event_id": "add-first", "action": "key_added", "key_id": "first-key",
                "effective_at": "2026-06-01T12:00:00Z",
                "registry_sha256": registry_snapshot_sha256(first),
            },
            {
                "event_id": "add-second", "action": "key_added", "key_id": "second-key",
                "effective_at": "2026-06-02T12:00:00Z",
                "registry_sha256": registry_snapshot_sha256(second),
            },
        ]
        records = [build_history_record(events[0], 1)]
        records.append(build_history_record(events[1], 2, records[0]["event_sha256"]))
        with self.assertRaisesRegex(
            RegistryHistoryError, "historical_registry_key_fingerprint_invalid"
        ):
            verify_registry_history(
                records, build_history_checkpoint(records),
                {
                    events[0]["registry_sha256"]: first,
                    events[1]["registry_sha256"]: second,
                },
            )

    def test_strict_history_verifies_every_snapshot_and_transition(self) -> None:
        first_snapshot = {
            "registry_version": "1.0",
            "keys": [{
                "key_id": "old-key", "status": "active",
                "public_key_sha256": "1" * 64,
            }],
        }
        second_snapshot = {
            "registry_version": "1.0",
            "keys": [{
                "key_id": "old-key", "status": "retired",
                "retired_at": "2026-06-02T12:00:00Z",
                "public_key_sha256": "1" * 64,
            }],
        }
        events = [
            {
                "event_id": "add-old", "action": "key_added", "key_id": "old-key",
                "effective_at": "2026-06-01T12:00:00Z",
                "registry_sha256": registry_snapshot_sha256(first_snapshot),
            },
            {
                "event_id": "retire-old", "action": "key_retired", "key_id": "old-key",
                "effective_at": "2026-06-02T12:00:00Z",
                "registry_sha256": registry_snapshot_sha256(second_snapshot),
            },
        ]
        records = [
            build_history_record(events[0], 1),
            build_history_record(events[1], 2),
        ]
        # Rebuild the second record with the correct previous link.
        records[1] = build_history_record(events[1], 2, records[0]["event_sha256"])
        report = verify_registry_history(
            records, build_history_checkpoint(records),
            {
                events[0]["registry_sha256"]: first_snapshot,
                events[1]["registry_sha256"]: second_snapshot,
            },
        )
        self.assertEqual(report["snapshot_verification"]["snapshot_count"], 2)

    def test_strict_history_rejects_snapshot_digest_substitution(self) -> None:
        snapshot = {
            "registry_version": "1.0",
            "keys": [{
                "key_id": "signing-key-2026", "status": "active",
                "public_key_sha256": "1" * 64,
            }],
        }
        event = {
            "event_id": "add-key", "action": "key_added",
            "key_id": "signing-key-2026", "effective_at": "2026-06-01T12:00:00Z",
            "registry_sha256": "a" * 64,
        }
        record = build_history_record(event, 1)
        with self.assertRaisesRegex(
            RegistryHistoryError, "registry_history_snapshot_digest_mismatch"
        ):
            verify_registry_history(
                [record], build_history_checkpoint([record]), {"a" * 64: snapshot}
            )

    def test_strict_history_rejects_missing_retirement_transition(self) -> None:
        active = {
            "registry_version": "1.0",
            "keys": [{
                "key_id": "old-key", "status": "active",
                "public_key_sha256": "1" * 64,
            }],
        }
        added_event = {
            "event_id": "add-old", "action": "key_added", "key_id": "old-key",
            "effective_at": "2026-06-01T12:00:00Z",
            "registry_sha256": registry_snapshot_sha256(active),
        }
        retirement_event = {
            "event_id": "retire-old", "action": "key_retired", "key_id": "old-key",
            "effective_at": "2026-06-02T12:00:00Z",
            # The digest is valid, but the post-retirement snapshot still says active.
            "registry_sha256": registry_snapshot_sha256(active),
        }
        first = build_history_record(added_event, 1)
        second = build_history_record(retirement_event, 2, first["event_sha256"])
        records = [first, second]
        with self.assertRaisesRegex(
            RegistryHistoryError, "history_key_retirement_snapshot_not_retired"
        ):
            verify_registry_history(
                records, build_history_checkpoint(records),
                {added_event["registry_sha256"]: active},
            )

    def test_strict_rotation_rejects_reuse_of_old_public_key_fingerprint(self) -> None:
        first = {
            "registry_version": "1.0",
            "keys": [{
                "key_id": "old-key", "status": "active",
                "public_key_sha256": "1" * 64,
            }],
        }
        rotated = {
            "registry_version": "1.0",
            "keys": [
                {
                    "key_id": "old-key", "status": "retired",
                    "retired_at": "2026-06-02T12:00:00Z",
                    "public_key_sha256": "1" * 64,
                },
                {
                    "key_id": "new-key", "status": "active",
                    "public_key_sha256": "1" * 64,
                },
            ],
        }
        events = [
            {
                "event_id": "add-old", "action": "key_added", "key_id": "old-key",
                "effective_at": "2026-06-01T12:00:00Z",
                "registry_sha256": registry_snapshot_sha256(first),
            },
            {
                "event_id": "rotate-old", "action": "key_rotated", "key_id": "old-key",
                "replacement_key_id": "new-key", "reason": "planned rotation",
                "effective_at": "2026-06-02T12:00:00Z",
                "registry_sha256": registry_snapshot_sha256(rotated),
            },
        ]
        first_record = build_history_record(events[0], 1)
        second_record = build_history_record(events[1], 2, first_record["event_sha256"])
        records = [first_record, second_record]
        with self.assertRaisesRegex(
            RegistryHistoryError, "historical_registry_public_key_fingerprint_duplicated"
        ):
            verify_registry_history(
                records, build_history_checkpoint(records),
                {
                    events[0]["registry_sha256"]: first,
                    events[1]["registry_sha256"]: rotated,
                },
            )

    def test_strict_history_rejects_inconsistent_rotation_snapshot(self) -> None:
        first = {
            "registry_version": "1.0",
            "keys": [{
                "key_id": "old-key", "status": "active",
                "public_key_sha256": "1" * 64,
            }],
        }
        after_rotation = {
            "registry_version": "1.0",
            "keys": [
                {
                    "key_id": "old-key", "status": "retired",
                    "retired_at": "2026-06-02T12:00:00Z",
                    "public_key_sha256": "1" * 64,
                },                {
                    "key_id": "new-key", "status": "revoked",
                    "public_key_sha256": "2" * 64,
                },
            ],
        }
        events = [
            {
                "event_id": "add-old", "action": "key_added", "key_id": "old-key",
                "effective_at": "2026-06-01T12:00:00Z",
                "registry_sha256": registry_snapshot_sha256(first),
            },
            {
                "event_id": "rotate-old", "action": "key_rotated", "key_id": "old-key",
                "replacement_key_id": "new-key", "reason": "planned rotation",
                "effective_at": "2026-06-02T12:00:00Z",
                "registry_sha256": registry_snapshot_sha256(after_rotation),
            },
        ]
        first_record = build_history_record(events[0], 1)
        second_record = build_history_record(events[1], 2, first_record["event_sha256"])
        records = [first_record, second_record]
        with self.assertRaisesRegex(
            RegistryHistoryError, "history_key_rotation_replacement_not_active"
        ):
            verify_registry_history(
                records, build_history_checkpoint(records),
                {
                    events[0]["registry_sha256"]: first,
                    events[1]["registry_sha256"]: after_rotation,
                },
            )



    def _strict_snapshot_history(self, event_specs):
        records = []
        snapshots = {}
        previous_hash = None
        for index, (event_data, snapshot) in enumerate(event_specs, start=1):
            event = {
                "event_id": f"strict-event-{index}",
                "effective_at": f"2026-06-0{index}T12:00:00Z",
                **event_data,
                "registry_sha256": registry_snapshot_sha256(snapshot),
            }
            record = build_history_record(event, index, previous_hash)
            records.append(record)
            snapshots[event["registry_sha256"]] = snapshot
            previous_hash = record["event_sha256"]
        return records, build_history_checkpoint(records), snapshots

    def test_strict_snapshot_transition_accepts_unrelated_unchanged_keys(self) -> None:
        key_a = {"key_id": "key-a", "status": "active", "public_key_sha256": "a" * 64}
        key_b = {"key_id": "key-b", "status": "active", "public_key_sha256": "b" * 64}
        retired_a = {**key_a, "status": "retired", "retired_at": "2026-06-03T12:00:00Z"}
        first = {"registry_version": "1.0", "keys": [key_a]}
        second = {"registry_version": "1.0", "keys": [key_a, key_b]}
        third = {"registry_version": "1.0", "keys": [retired_a, key_b]}
        records, checkpoint, snapshots = self._strict_snapshot_history([
            ({"action": "key_added", "key_id": "key-a"}, first),
            ({"action": "key_added", "key_id": "key-b"}, second),
            ({"action": "key_retired", "key_id": "key-a"}, third),
        ])
        report = verify_registry_history(records, checkpoint, snapshots)
        self.assertEqual(report["snapshot_verification"]["snapshot_count"], 3)

    def test_strict_snapshot_rejects_unrelated_entry_mutation(self) -> None:
        key_a = {"key_id": "key-a", "status": "active", "public_key_sha256": "a" * 64}
        key_b = {"key_id": "key-b", "status": "active", "public_key_sha256": "b" * 64}
        changed_b = {**key_b, "allowed_producers": ["attacker"]}
        retired_a = {**key_a, "status": "retired", "retired_at": "2026-06-03T12:00:00Z"}
        first = {"registry_version": "1.0", "keys": [key_a]}
        second = {"registry_version": "1.0", "keys": [key_a, key_b]}
        third = {"registry_version": "1.0", "keys": [retired_a, changed_b]}
        records, checkpoint, snapshots = self._strict_snapshot_history([
            ({"action": "key_added", "key_id": "key-a"}, first),
            ({"action": "key_added", "key_id": "key-b"}, second),
            ({"action": "key_retired", "key_id": "key-a"}, third),
        ])
        with self.assertRaisesRegex(RegistryHistoryError, "history_unrelated_key_entry_changed"):
            verify_registry_history(records, checkpoint, snapshots)

    def test_strict_snapshot_rejects_unrelated_fingerprint_substitution(self) -> None:
        key_a = {"key_id": "key-a", "status": "active", "public_key_sha256": "a" * 64}
        key_b = {"key_id": "key-b", "status": "active", "public_key_sha256": "b" * 64}
        changed_b = {**key_b, "public_key_sha256": "c" * 64}
        retired_a = {**key_a, "status": "retired", "retired_at": "2026-06-03T12:00:00Z"}
        first = {"registry_version": "1.0", "keys": [key_a]}
        second = {"registry_version": "1.0", "keys": [key_a, key_b]}
        third = {"registry_version": "1.0", "keys": [retired_a, changed_b]}
        records, checkpoint, snapshots = self._strict_snapshot_history([
            ({"action": "key_added", "key_id": "key-a"}, first),
            ({"action": "key_added", "key_id": "key-b"}, second),
            ({"action": "key_retired", "key_id": "key-a"}, third),
        ])
        with self.assertRaisesRegex(RegistryHistoryError, "history_unrelated_key_entry_changed"):
            verify_registry_history(records, checkpoint, snapshots)

    def test_strict_snapshot_rejects_key_deletion_during_lifecycle_transition(self) -> None:
        key_a = {"key_id": "key-a", "status": "active", "public_key_sha256": "a" * 64}
        key_b = {"key_id": "key-b", "status": "active", "public_key_sha256": "b" * 64}
        first = {"registry_version": "1.0", "keys": [key_a]}
        second = {"registry_version": "1.0", "keys": [key_a, key_b]}
        third = {"registry_version": "1.0", "keys": [
            {**key_a, "status": "retired", "retired_at": "2026-06-03T12:00:00Z"}
        ]}
        records, checkpoint, snapshots = self._strict_snapshot_history([
            ({"action": "key_added", "key_id": "key-a"}, first),
            ({"action": "key_added", "key_id": "key-b"}, second),
            ({"action": "key_retired", "key_id": "key-a"}, third),
        ])
        with self.assertRaisesRegex(RegistryHistoryError, "history_snapshot_key_set_transition_mismatch"):
            verify_registry_history(records, checkpoint, snapshots)

    def test_strict_snapshot_rejects_retirement_timestamp_drift(self) -> None:
        active = {"key_id": "key-a", "status": "active", "public_key_sha256": "a" * 64}
        retired = {**active, "status": "retired", "retired_at": "2026-06-09T12:00:00Z"}
        first = {"registry_version": "1.0", "keys": [active]}
        second = {"registry_version": "1.0", "keys": [retired]}
        records, checkpoint, snapshots = self._strict_snapshot_history([
            ({"action": "key_added", "key_id": "key-a"}, first),
            ({"action": "key_retired", "key_id": "key-a"}, second),
        ])
        with self.assertRaisesRegex(RegistryHistoryError, "history_key_retirement_snapshot_time_mismatch"):
            verify_registry_history(records, checkpoint, snapshots)

    def test_strict_snapshot_rejects_initial_unregistered_entries(self) -> None:
        first = {"registry_version": "1.0", "keys": [
            {"key_id": "key-a", "status": "active", "public_key_sha256": "a" * 64},
            {"key_id": "injected", "status": "active", "public_key_sha256": "b" * 64},
        ]}
        records, checkpoint, snapshots = self._strict_snapshot_history([
            ({"action": "key_added", "key_id": "key-a"}, first),
        ])
        with self.assertRaisesRegex(RegistryHistoryError, "history_initial_snapshot_contains_unregistered_keys"):
            verify_registry_history(records, checkpoint, snapshots)

    def test_strict_snapshot_rejects_unreferenced_snapshot_material(self) -> None:
        active = {"registry_version": "1.0", "keys": [
            {"key_id": "key-a", "status": "active", "public_key_sha256": "a" * 64}
        ]}
        records, checkpoint, snapshots = self._strict_snapshot_history([
            ({"action": "key_added", "key_id": "key-a"}, active),
        ])
        snapshots["f" * 64] = {"registry_version": "1.0", "keys": []}
        with self.assertRaisesRegex(RegistryHistoryError, "history_snapshot_set_mismatch"):
            verify_registry_history(records, checkpoint, snapshots)

    def test_strict_rotation_rejects_unrelated_registry_changes(self) -> None:
        old = {"key_id": "old", "status": "active", "public_key_sha256": "a" * 64}
        unrelated = {"key_id": "other", "status": "active", "public_key_sha256": "b" * 64}
        changed_unrelated = {**unrelated, "public_key_sha256": "c" * 64}
        replacement = {"key_id": "new", "status": "active", "public_key_sha256": "d" * 64}
        initial = {"registry_version": "1.0", "keys": [old]}
        added = {"registry_version": "1.0", "keys": [old, unrelated]}
        rotated = {"registry_version": "1.0", "keys": [
            {**old, "status": "retired", "retired_at": "2026-06-03T12:00:00Z"},
            changed_unrelated,
            replacement,
        ]}
        records, checkpoint, snapshots = self._strict_snapshot_history([
            ({"action": "key_added", "key_id": "old"}, initial),
            ({"action": "key_added", "key_id": "other"}, added),
            ({"action": "key_rotated", "key_id": "old", "replacement_key_id": "new", "reason": "planned rotation"}, rotated),
        ])
        with self.assertRaisesRegex(RegistryHistoryError, "history_unrelated_key_entry_changed"):
            verify_registry_history(records, checkpoint, snapshots)


    def test_rfc3161_reuses_shared_trust_snapshot_without_rereading_ca(self) -> None:
        import trust_registry_history

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            response = root / "response.tsr"
            ca_file = root / "trusted-ca.pem"
            response.write_bytes(b"timestamp response")
            ca_file.write_bytes(
                b"-----BEGIN CERTIFICATE-----\nYWJj\n-----END CERTIFICATE-----\n"
            )
            snapshot = _make_rfc3161_trust_snapshot_from_pinned_paths(trusted_ca_file=ca_file)
            details = subprocess.CompletedProcess(
                args=["openssl"], returncode=0,
                stdout="Time Stamp: Nov 28 11:22:33 2026 GMT", stderr=""
            )
            verified = subprocess.CompletedProcess(
                args=["openssl"], returncode=0, stdout="Verification: OK", stderr=""
            )
            original_read = trust_registry_history.read_regular_file
            with (
                patch("trust_registry_history.read_regular_file", wraps=original_read) as read_file,
                patch(
                    "trust_registry_history._run_bounded_process",
                    side_effect=[details, verified],
                ),
            ):
                report = verify_rfc3161_timestamp(
                    b"exact signed data", response, ca_file,
                    trust_snapshot=snapshot,
                )
        self.assertEqual(report["status"], "verified")
        self.assertEqual(read_file.call_count, 1)
        self.assertEqual(read_file.call_args.args[1], "response.tsr")

    def test_rfc3161_uses_pinned_snapshots_after_source_paths_are_replaced(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            response = root / "response.tsr"
            ca_file = root / "trusted-ca.pem"
            response.write_bytes(b"original timestamp response")
            ca_file.write_bytes(b"original trusted CA")
            details = subprocess.CompletedProcess(
                args=["openssl"], returncode=0,
                stdout="Time Stamp: Nov 28 11:22:33 2026 GMT", stderr=""
            )
            verified = subprocess.CompletedProcess(
                args=["openssl"], returncode=0, stdout="Verification: OK", stderr=""
            )
            real_run = trust_registry_history._run_bounded_process
            calls = 0

            def replace_sources_after_snapshot(*args, **kwargs):
                nonlocal calls
                calls += 1
                command = args[0]
                if calls == 1:
                    response.write_bytes(b"attacker replacement response")
                    ca_file.write_bytes(b"attacker replacement CA")
                    return details
                if calls == 2:
                    response_snapshot = Path(command[command.index("-in") + 1])
                    ca_snapshot = Path(command[command.index("-CAfile") + 1])
                    self.assertEqual(response_snapshot.read_bytes(), b"original timestamp response")
                    self.assertEqual(ca_snapshot.read_bytes(), b"original trusted CA")
                    return verified
                return real_run(*args, **kwargs)

            with patch(
                "trust_registry_history._run_bounded_process",
                side_effect=replace_sources_after_snapshot,
            ):
                report = verify_rfc3161_timestamp(b"exact signed data", response, ca_file)
            self.assertEqual(report["status"], "verified")
            self.assertEqual(calls, 2)
            self.assertEqual(response.read_bytes(), b"attacker replacement response")
            self.assertEqual(ca_file.read_bytes(), b"attacker replacement CA")

    def test_strict_history_rejects_duplicate_public_key_fingerprints(self) -> None:
        fingerprint = "a" * 64
        snapshot = {"registry_version": "1.0", "keys": [
            {"key_id": "key-a", "status": "active", "public_key_sha256": fingerprint},
            {"key_id": "key-alias", "status": "active", "public_key_sha256": fingerprint},
        ]}
        records, checkpoint, snapshots = self._strict_snapshot_history([
            ({"action": "key_added", "key_id": "key-a"}, snapshot),
        ])
        with self.assertRaisesRegex(
            RegistryHistoryError,
            "historical_registry_public_key_fingerprint_duplicated",
        ):
            verify_registry_history(records, checkpoint, snapshots)


    def test_rfc3161_required_revocation_rejects_missing_crl_pair(self) -> None:
        with self.assertRaisesRegex(
            RegistryHistoryError, "tsa_revocation_crls_required"
        ):
            verify_rfc3161_timestamp(
                b"timestamped data",
                Path("missing-response.tsr"),
                Path("missing-trust.pem"),
                require_tsa_revocation=True,
            )

    def test_rfc3161_rejects_incomplete_historical_current_crl_pair(self) -> None:
        with self.assertRaisesRegex(
            RegistryHistoryError,
            "historical_and_current_tsa_crls_must_be_supplied_together",
        ):
            verify_rfc3161_timestamp(
                b"timestamped data",
                Path("missing-response.tsr"),
                Path("missing-trust.pem"),
                historical_tsa_crl_file=Path("historical.crl"),
            )


if __name__ == "__main__":
    unittest.main()