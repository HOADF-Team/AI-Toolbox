"""Ephemeral local RFC 3161 TSA and CRL fixture for offline security tests.

All keys, certificates, CRLs, requests, and responses are created beneath the
caller's temporary directory. No public TSA or network connection is used.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID


class LocalRfc3161TSA:
    """One temporary local TSA that can issue tokens and CA-signed CRLs."""

    def __init__(
        self,
        root: Path,
        tsa_eku: str | None = "critical,timeStamping",
        tsa_crl_issuer: str | None = None,
        tsa_crl_reasons: str | None = None,
    ) -> None:
        root.mkdir(parents=True, exist_ok=True)
        crl_distribution_point_config = ""
        if tsa_crl_issuer is not None or tsa_crl_reasons is not None:
            crl_distribution_point_config = (
                "crlDistributionPoints = tsa_crl_distribution_points\n"
                "[ tsa_crl_distribution_points ]\n"
                "fullname = URI:http://crl.example.test/issuer.crl\n"
            )
            if tsa_crl_issuer is not None:
                crl_distribution_point_config += (
                    "CRLissuer = dirName:tsa_crl_issuer\n"
                )
            reason_flags = tsa_crl_reasons
            if reason_flags is None and tsa_crl_issuer is not None:
                reason_flags = "keyCompromise"
            if reason_flags is not None:
                crl_distribution_point_config += f"reasons = {reason_flags}\n"
            if tsa_crl_issuer is not None:
                crl_distribution_point_config += (
                    "[ tsa_crl_issuer ]\n"
                    f"CN = {tsa_crl_issuer}\n"
                )
        self.root = root
        self.ca_key = root / "tsa-root.key"
        self.ca_cert = root / "tsa-root.pem"
        self.tsa_key = root / "tsa-signer.key"
        self.tsa_csr = root / "tsa-signer.csr"
        self.tsa_cert = root / "tsa-signer.pem"
        self.tsa_ext = root / "tsa-signer.ext"
        self.ca_config = root / "ca.cnf"
        self.config = root / "tsa.cnf"
        self.serial = root / "tsa.srl"
        self.ca_serial = root / "serial"
        self.database = root / "index.txt"
        self.crl_number = root / "crlnumber"
        self.new_certs = root / "newcerts"
        self.historical_crl = root / "tsa-historical.crl"
        self.counter = 0

        self.new_certs.mkdir()
        self.database.write_text("", encoding="ascii")
        self.ca_serial.write_text("1000\n", encoding="ascii")
        self.serial.write_text("01\n", encoding="ascii")
        self.crl_number.write_text("1000\n", encoding="ascii")
        self._run_openssl(
            "req", "-x509", "-newkey", "rsa:2048", "-nodes",
            "-keyout", str(self.ca_key), "-out", str(self.ca_cert),
            "-subj", "/CN=HOADF Ephemeral Test Root", "-days", "3",
            "-addext", "basicConstraints=critical,CA:TRUE",
            "-addext", "keyUsage=critical,keyCertSign,cRLSign",
            "-addext", "subjectKeyIdentifier=hash",
        )
        self._run_openssl(
            "req", "-new", "-newkey", "rsa:2048", "-nodes",
            "-keyout", str(self.tsa_key), "-out", str(self.tsa_csr),
            "-subj", "/CN=HOADF Ephemeral Test TSA",
        )
        eku_line = f"extendedKeyUsage = {tsa_eku}\n" if tsa_eku is not None else ""
        self.tsa_ext.write_text(
            "[ v3_tsa ]\n"
            "basicConstraints = critical,CA:FALSE\n"
            "keyUsage = critical,digitalSignature,nonRepudiation\n"
            + eku_line
            + "subjectKeyIdentifier = hash\n"
            + "authorityKeyIdentifier = keyid,issuer\n",
            encoding="utf-8",
        )
        self.ca_config.write_text(
            "[ ca ]\n"
            "default_ca = CA_default\n"
            "[ CA_default ]\n"
            f"dir = {root}\n"
            "database = $dir/index.txt\n"
            "new_certs_dir = $dir/newcerts\n"
            "certificate = $dir/tsa-root.pem\n"
            "private_key = $dir/tsa-root.key\n"
            "serial = $dir/serial\n"
            "crlnumber = $dir/crlnumber\n"
            "default_md = sha256\n"
            "default_days = 2\n"
            "default_crl_days = 2\n"
            "crl_extensions = crl_ext\n"
            "policy = policy_any\n"
            "x509_extensions = v3_tsa\n"
            "unique_subject = no\n"
            "[ crl_ext ]\n"
            "authorityKeyIdentifier = keyid:always\n"
            "[ policy_any ]\n"
            "commonName = supplied\n"
            "[ v3_tsa ]\n"
            "basicConstraints = critical,CA:FALSE\n"
            "keyUsage = critical,digitalSignature,nonRepudiation\n"
            + eku_line
            + "subjectKeyIdentifier = hash\n"
            "authorityKeyIdentifier = keyid,issuer\n"
            + crl_distribution_point_config
            + "[ v3_intermediate_ca ]\n"
            "basicConstraints = critical,CA:TRUE,pathlen:0\n"
            "keyUsage = critical,keyCertSign,cRLSign\n"
            "subjectKeyIdentifier = hash\n"
            "authorityKeyIdentifier = keyid,issuer\n",
            encoding="utf-8",
        )
        self._run_openssl(
            "ca", "-batch", "-notext", "-config", str(self.ca_config),
            "-extensions", "v3_tsa", "-in", str(self.tsa_csr),
            "-out", str(self.tsa_cert),
        )
        self.serial.write_text("01\n", encoding="ascii")
        self.config.write_text(
            "[ tsa ]\n"
            "default_tsa = tsa_config1\n"
            "[ tsa_config1 ]\n"
            f"serial = {self.serial}\n"
            "crypto_device = builtin\n"
            f"signer_cert = {self.tsa_cert}\n"
            f"certs = {self.ca_cert}\n"
            f"signer_key = {self.tsa_key}\n"
            "signer_digest = sha256\n"
            "default_policy = 1.2.3.4.1\n"
            "digests = sha256, sha384, sha512\n"
            "accuracy = secs:1\n"
            "ordering = yes\n"
            "tsa_name = yes\n"
            "ess_cert_id_chain = no\n",
            encoding="utf-8",
        )
        self.generate_crl(self.historical_crl)

    def configure_one_octet_key_identifiers(
        self,
        *,
        include_tsa_aki: bool = True,
        competing_root_same_serial: bool = False,
        tsa_aki_dns_only: bool = False,
    ) -> tuple[Path, Path, Path]:
        """Create same-DN trust anchors with distinct one-octet SKI/AKI values.

        Optional collision parameters model an issuer-serial collision and a
        DNS-only authorityCertIssuer without a keyIdentifier.
        """
        from datetime import datetime, timedelta, timezone

        from cryptography.x509.oid import ExtendedKeyUsageOID
        root_key = serialization.load_pem_private_key(
            self.ca_key.read_bytes(), password=None
        )
        original_root = x509.load_pem_x509_certificate(self.ca_cert.read_bytes())
        tsa_key = serialization.load_pem_private_key(
            self.tsa_key.read_bytes(), password=None
        )
        original_tsa = x509.load_pem_x509_certificate(self.tsa_cert.read_bytes())
        now = datetime.now(timezone.utc)

        root_a = (
            x509.CertificateBuilder()
            .subject_name(original_root.subject)
            .issuer_name(original_root.subject)
            .public_key(original_root.public_key())
            .serial_number(original_root.serial_number)
            .not_valid_before(now - timedelta(days=1))
            .not_valid_after(now + timedelta(days=10))
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
            .add_extension(
                x509.KeyUsage(
                    digital_signature=False, content_commitment=False,
                    key_encipherment=False, data_encipherment=False,
                    key_agreement=False, key_cert_sign=True, crl_sign=True,
                    encipher_only=None, decipher_only=None,
                ),
                critical=True,
            )
            .add_extension(x509.SubjectKeyIdentifier(b"\x01"), critical=False)
            .add_extension(
                x509.AuthorityKeyIdentifier(b"\x01", None, None), critical=False
            )
            .sign(root_key, hashes.SHA256())
        )
        self.ca_cert.write_bytes(root_a.public_bytes(serialization.Encoding.PEM))

        competing_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        competing_cert = (
            x509.CertificateBuilder()
            .subject_name(original_root.subject)
            .issuer_name(original_root.subject)
            .public_key(competing_key.public_key())
            .serial_number(
                original_root.serial_number
                if competing_root_same_serial
                else original_root.serial_number + 1
            )
            .not_valid_before(now - timedelta(days=1))
            .not_valid_after(now + timedelta(days=10))
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
            .add_extension(
                x509.KeyUsage(
                    digital_signature=False, content_commitment=False,
                    key_encipherment=False, data_encipherment=False,
                    key_agreement=False, key_cert_sign=True, crl_sign=True,
                    encipher_only=None, decipher_only=None,
                ),
                critical=True,
            )
            .add_extension(x509.SubjectKeyIdentifier(b"\x02"), critical=False)
            .add_extension(
                x509.AuthorityKeyIdentifier(b"\x02", None, None), critical=False
            )
            .sign(competing_key, hashes.SHA256())
        )
        competing_cert_path = self.root / "competing-root.pem"
        competing_key_path = self.root / "competing-root.key"
        competing_cert_path.write_bytes(
            competing_cert.public_bytes(serialization.Encoding.PEM)
        )
        competing_key_path.write_bytes(
            competing_key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.TraditionalOpenSSL,
                serialization.NoEncryption(),
            )
        )

        tsa_builder = (
            x509.CertificateBuilder()
            .subject_name(original_tsa.subject)
            .issuer_name(root_a.subject)
            .public_key(original_tsa.public_key())
            .serial_number(original_tsa.serial_number)
            .not_valid_before(now - timedelta(days=1))
            .not_valid_after(now + timedelta(days=5))
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(
                x509.KeyUsage(
                    digital_signature=True, content_commitment=True,
                    key_encipherment=False, data_encipherment=False,
                    key_agreement=False, key_cert_sign=False, crl_sign=False,
                    encipher_only=None, decipher_only=None,
                ),
                critical=True,
            )
            .add_extension(
                x509.ExtendedKeyUsage([ExtendedKeyUsageOID.TIME_STAMPING]),
                critical=True,
            )
            .add_extension(x509.SubjectKeyIdentifier(b"\x03"), critical=False)
        )
        if tsa_aki_dns_only:
            tsa_builder = tsa_builder.add_extension(
                x509.AuthorityKeyIdentifier(
                    None,
                    [x509.DNSName("ca.example.test")],
                    original_root.serial_number,
                ),
                critical=False,
            )
        elif include_tsa_aki:
            tsa_builder = tsa_builder.add_extension(
                x509.AuthorityKeyIdentifier(b"\x01", None, None), critical=False
            )
        tsa_certificate = tsa_builder.sign(root_key, hashes.SHA256())
        self.tsa_cert.write_bytes(
            tsa_certificate.public_bytes(serialization.Encoding.PEM)
        )

        trust_bundle = self.root / "one-octet-trust-bundle.pem"
        trust_bundle.write_bytes(
            self.ca_cert.read_bytes() + b"\n" + competing_cert_path.read_bytes()
        )

        historical_root_a = self.generate_crl(self.root / "root-a-historical.crl")
        historical_root_b = self._generate_competing_root_crl(
            competing_cert, competing_key, 1, b"\x02",
            self.root / "root-b-historical.crl",
        )
        current_root_a = self.generate_crl(self.root / "root-a-current.crl")
        current_root_b = self._generate_competing_root_crl(
            competing_cert, competing_key, 2, b"\x02",
            self.root / "root-b-current.crl",
        )

        historical_bundle = self.root / "one-octet-historical-crls.pem"
        historical_bundle.write_bytes(
            historical_root_a.read_bytes() + b"\n" + historical_root_b.read_bytes()
        )
        current_bundle = self.root / "one-octet-current-crls.pem"
        current_bundle.write_bytes(
            current_root_a.read_bytes() + b"\n" + current_root_b.read_bytes()
        )
        return trust_bundle, historical_bundle, current_bundle

    @staticmethod
    def _generate_competing_root_crl(
        certificate: x509.Certificate,
        private_key: rsa.RSAPrivateKey,
        number: int,
        key_identifier: bytes,
        destination: Path,
    ) -> Path:
        """Generate an isolated CRL for the same-DN competing test root."""
        from datetime import datetime, timedelta, timezone

        now = datetime.now(timezone.utc)
        crl = (
            x509.CertificateRevocationListBuilder()
            .issuer_name(certificate.subject)
            .last_update(now - timedelta(minutes=1))
            .next_update(now + timedelta(days=2))
            .add_extension(
                x509.AuthorityKeyIdentifier(key_identifier, None, None),
                critical=False,
            )
            .add_extension(x509.CRLNumber(number), critical=False)
            .sign(private_key, hashes.SHA256())
        )
        destination.write_bytes(crl.public_bytes(serialization.Encoding.PEM))
        return destination

    @staticmethod
    def _run_openssl(*args: str) -> None:
        completed = subprocess.run(
            ["openssl", *args], check=False, capture_output=True, text=True, timeout=30
        )
        if completed.returncode != 0:
            raise RuntimeError(
                f"OpenSSL command failed: {args!r}; "
                f"stdout={completed.stdout}; stderr={completed.stderr}"
            )

    def issue(self, data: bytes) -> Path:
        """Issue one RFC 3161 token for exact data bytes."""
        if not isinstance(data, bytes) or not data:
            raise ValueError("timestamp data must be non-empty bytes")
        self.counter += 1
        stem = f"timestamp-{self.counter:03d}"
        data_path = self.root / f"{stem}.bin"
        request_path = self.root / f"{stem}.tsq"
        response_path = self.root / f"{stem}.tsr"
        data_path.write_bytes(data)
        self._run_openssl(
            "ts", "-query", "-data", str(data_path), "-sha256", "-cert",
            "-out", str(request_path),
        )
        self._run_openssl(
            "ts", "-reply", "-config", str(self.config), "-queryfile",
            str(request_path), "-out", str(response_path),
        )
        return response_path

    @staticmethod
    def _replace_der_certificate(data: bytes, original: bytes, replacement: bytes) -> bytes:
        """Replace one DER certificate and rebuild enclosing definite-length TLVs."""
        def read_tlv(payload: bytes, offset: int) -> tuple[int, int, int]:
            if offset < 0 or offset + 2 > len(payload):
                raise ValueError("truncated DER value")
            tag = payload[offset]
            if tag & 0x1F == 0x1F:
                raise ValueError("high-tag-number DER form is unsupported")
            first_length = payload[offset + 1]
            content_start = offset + 2
            if first_length < 0x80:
                length = first_length
            else:
                length_octets = first_length & 0x7F
                if (
                    length_octets == 0
                    or length_octets > 4
                    or content_start + length_octets > len(payload)
                ):
                    raise ValueError("invalid DER length")
                length = int.from_bytes(
                    payload[content_start:content_start + length_octets], "big"
                )
                content_start += length_octets
            content_end = content_start + length
            if content_end > len(payload):
                raise ValueError("truncated DER content")
            return tag, content_start, content_end

        def encode_length(length: int) -> bytes:
            if length < 0x80:
                return bytes([length])
            encoded = length.to_bytes((length.bit_length() + 7) // 8, "big")
            return bytes([0x80 | len(encoded)]) + encoded

        replaced = False

        def rebuild(payload: bytes) -> bytes:
            nonlocal replaced
            output = bytearray()
            offset = 0
            while offset < len(payload):
                tag, content_start, content_end = read_tlv(payload, offset)
                encoded_value = payload[offset:content_end]
                if encoded_value == original:
                    if replaced:
                        raise ValueError("duplicate embedded TSA certificate")
                    output.extend(replacement)
                    replaced = True
                elif tag & 0x20:
                    content = rebuild(payload[content_start:content_end])
                    output.append(tag)
                    output.extend(encode_length(len(content)))
                    output.extend(content)
                else:
                    output.extend(encoded_value)
                offset = content_end
            return bytes(output)

        result = rebuild(data)
        if not replaced:
            raise ValueError("embedded TSA certificate not found in timestamp response")
        return result

    def create_alternate_tsa_certificate(self, tsa_eku: str | None) -> Path:
        """Create a same-key, same-issuer, same-serial TSA certificate with another EKU."""
        serial_result = subprocess.run(
            ["openssl", "x509", "-in", str(self.tsa_cert), "-noout", "-serial"],
            check=False, capture_output=True, text=True, timeout=20,
        )
        if serial_result.returncode != 0 or "=" not in serial_result.stdout:
            raise RuntimeError("Unable to read TSA certificate serial")
        serial = serial_result.stdout.strip().split("=", 1)[1]
        extension_file = self.root / "tsa-alternate-signer.ext"
        alternate_certificate = self.root / "tsa-alternate-signer.pem"
        eku_line = f"extendedKeyUsage = {tsa_eku}\n" if tsa_eku is not None else ""
        extension_file.write_text(
            "[ v3_tsa ]\n"
            "basicConstraints = critical,CA:FALSE\n"
            "keyUsage = critical,digitalSignature,nonRepudiation\n"
            + eku_line
            + "subjectKeyIdentifier = hash\n"
            + "authorityKeyIdentifier = keyid,issuer\n",
            encoding="utf-8",
        )
        self._run_openssl(
            "x509", "-req", "-in", str(self.tsa_csr),
            "-CA", str(self.ca_cert), "-CAkey", str(self.ca_key),
            "-set_serial", f"0x{serial}", "-days", "2",
            "-extfile", str(extension_file), "-extensions", "v3_tsa",
            "-out", str(alternate_certificate),
        )
        return alternate_certificate

    def reissue_certificate_with_validity(
        self,
        certificate_path: Path,
        issuer_key_path: Path,
        destination: Path,
        not_before,
        not_after,
    ) -> Path:
        """Reissue a certificate with controlled UTC validity and unchanged identity/key."""
        from datetime import datetime, timezone

        certificate = x509.load_pem_x509_certificate(certificate_path.read_bytes())
        if (
            not isinstance(not_before, datetime)
            or not isinstance(not_after, datetime)
            or not_before.tzinfo is None
            or not_after.tzinfo is None
            or not_before.utcoffset() is None
            or not_after.utcoffset() is None
        ):
            raise ValueError("certificate validity bounds must be timezone-aware")
        start = not_before.astimezone(timezone.utc).replace(tzinfo=None)
        end = not_after.astimezone(timezone.utc).replace(tzinfo=None)
        if start >= end:
            raise ValueError("certificate notBefore must precede notAfter")
        issuer_key = serialization.load_pem_private_key(
            issuer_key_path.read_bytes(), password=None
        )
        builder = (
            x509.CertificateBuilder()
            .subject_name(certificate.subject)
            .issuer_name(certificate.issuer)
            .public_key(certificate.public_key())
            .serial_number(certificate.serial_number)
            .not_valid_before(start)
            .not_valid_after(end)
        )
        for extension in certificate.extensions:
            builder = builder.add_extension(
                extension.value, critical=extension.critical
            )
        replacement = builder.sign(issuer_key, hashes.SHA256())
        destination.write_bytes(
            replacement.public_bytes(serialization.Encoding.PEM)
        )
        return destination

    def replace_embedded_tsa_certificate(
        self, response: Path, alternate_certificate: Path
    ) -> None:
        """Replace the CMS signer cert without changing the token's signing key."""
        original_der_path = self.root / "tsa-original-signer.der"
        alternate_der_path = self.root / "tsa-alternate-signer.der"
        self._run_openssl(
            "x509", "-in", str(self.tsa_cert), "-outform", "DER",
            "-out", str(original_der_path),
        )
        self._run_openssl(
            "x509", "-in", str(alternate_certificate), "-outform", "DER",
            "-out", str(alternate_der_path),
        )
        original_der = original_der_path.read_bytes()
        replacement_der = alternate_der_path.read_bytes()
        response.write_bytes(
            self._replace_der_certificate(
                response.read_bytes(), original_der, replacement_der
            )
        )

    def issue_intermediate_ca(
        self,
        name: str = "intermediate",
        name_constraints: str | None = None,
        policy_constraints: str | None = None,
    ) -> Path:
        """Issue a temporary CA certificate, optionally with name constraints."""
        key = self.root / f"{name}.key"
        csr = self.root / f"{name}.csr"
        certificate = self.root / f"{name}.pem"
        self.intermediate_key = key
        self._run_openssl(
            "req", "-new", "-newkey", "rsa:2048", "-nodes",
            "-keyout", str(key), "-out", str(csr), "-subj",
            f"/CN=HOADF Ephemeral {name}",
        )
        config_path = self.ca_config
        extension_name = "v3_intermediate_ca"
        if name_constraints is not None or policy_constraints is not None:
            config_path = self.root / f"{name}-root-ca.cnf"
            constrained_extensions = (
                "\n[v3_intermediate_ca_constrained]\n"
                "basicConstraints = critical,CA:TRUE,pathlen:0\n"
                "keyUsage = critical,keyCertSign,cRLSign\n"
                "subjectKeyIdentifier = hash\n"
                "authorityKeyIdentifier = keyid,issuer\n"
            )
            if name_constraints is not None:
                constrained_extensions += f"nameConstraints = critical,{name_constraints}\n"
            if policy_constraints is not None:
                constrained_extensions += f"policyConstraints = critical,{policy_constraints}\n"
            config_path.write_text(
                self.ca_config.read_text(encoding="utf-8") + constrained_extensions,
                encoding="utf-8",
            )
            extension_name = "v3_intermediate_ca_constrained"
        self._run_openssl(
            "ca", "-batch", "-notext", "-config", str(config_path),
            "-extensions", extension_name, "-in", str(csr),
            "-out", str(certificate),
        )
        return certificate

    def configure_tsa_through_intermediate(
        self,
        intermediate_cert: Path,
        san: str,
    ) -> None:
        """Reissue the TSA signer through an intermediate with the given SAN."""
        intermediate_key = getattr(self, "intermediate_key", None)
        if not isinstance(intermediate_key, Path):
            raise RuntimeError("intermediate CA key is unavailable")
        self.intermediate_cert = intermediate_cert
        self.tsa_csr = self.root / "intermediate-tsa.csr"
        self.tsa_cert = self.root / "intermediate-tsa.pem"
        self._run_openssl(
            "req", "-new", "-key", str(self.tsa_key),
            "-out", str(self.tsa_csr), "-subj",
            "/CN=HOADF Ephemeral Test TSA",
        )

        ca_database = self.root / "intermediate-index.txt"
        ca_new_certs = self.root / "intermediate-newcerts"
        ca_serial = self.root / "intermediate-serial"
        ca_crlnumber = self.root / "intermediate-crlnumber"
        ca_new_certs.mkdir()
        ca_database.write_text("", encoding="ascii")
        ca_serial.write_text("2000\n", encoding="ascii")
        ca_crlnumber.write_text("2000\n", encoding="ascii")
        self.ca_config = self.root / "intermediate-ca.cnf"
        self.ca_config.write_text(
            "[ ca ]\ndefault_ca = CA_default\n"
            "[ CA_default ]\n"
            f"dir = {self.root}\n"
            f"database = {ca_database}\n"
            f"new_certs_dir = {ca_new_certs}\n"
            f"certificate = {intermediate_cert}\n"
            f"private_key = {intermediate_key}\n"
            f"serial = {ca_serial}\n"
            f"crlnumber = {ca_crlnumber}\n"
            "default_md = sha256\n"
            "default_days = 2\n"
            "default_crl_days = 2\n"
            "crl_extensions = crl_ext\n"
            "policy = policy_any\n"
            "x509_extensions = v3_tsa\n"
            "unique_subject = no\n"
            "[ crl_ext ]\n"
            "authorityKeyIdentifier = keyid:always\n"
            "[ policy_any ]\n"
            "commonName = supplied\n"
            "[ v3_tsa ]\n"
            "basicConstraints = critical,CA:FALSE\n"
            "keyUsage = critical,digitalSignature,nonRepudiation\n"
            "extendedKeyUsage = critical,timeStamping\n"
            "subjectKeyIdentifier = hash\n"
            "authorityKeyIdentifier = keyid,issuer\n"
            f"subjectAltName = {san}\n",
            encoding="utf-8",
        )
        self._run_openssl(
            "ca", "-batch", "-notext", "-config", str(self.ca_config),
            "-extensions", "v3_tsa", "-in", str(self.tsa_csr),
            "-out", str(self.tsa_cert),
        )
        self.config.write_text(
            "[ tsa ]\ndefault_tsa = tsa_config1\n"
            "[ tsa_config1 ]\n"
            f"serial = {self.serial}\n"
            "crypto_device = builtin\n"
            f"signer_cert = {self.tsa_cert}\n"
            f"certs = {intermediate_cert}\n"
            f"signer_key = {self.tsa_key}\n"
            "signer_digest = sha256\n"
            "default_policy = 1.2.3.4.1\n"
            "digests = sha256, sha384, sha512\n"
            "accuracy = secs:1\n"
            "ordering = yes\n"
            "tsa_name = yes\n"
            "ess_cert_id_chain = no\n",
            encoding="utf-8",
        )

    def configure_tsa_with_mixed_crl_distribution_points(
        self, delegated_issuer: str
    ) -> None:
        """Reissue the TSA certificate with direct and delegated CRL DPs."""
        certificate = x509.load_pem_x509_certificate(self.tsa_cert.read_bytes())
        issuer_key = serialization.load_pem_private_key(
            self.ca_key.read_bytes(), password=None
        )
        builder = (
            x509.CertificateBuilder()
            .subject_name(certificate.subject)
            .issuer_name(certificate.issuer)
            .public_key(certificate.public_key())
            .serial_number(certificate.serial_number)
            .not_valid_before(certificate.not_valid_before_utc)
            .not_valid_after(certificate.not_valid_after_utc)
        )
        for extension in certificate.extensions:
            if extension.oid != x509.ExtensionOID.CRL_DISTRIBUTION_POINTS:
                builder = builder.add_extension(
                    extension.value, critical=extension.critical
                )
        issuer_name = x509.Name([
            x509.NameAttribute(NameOID.COMMON_NAME, delegated_issuer)
        ])
        distribution_points = [
            x509.DistributionPoint(
                full_name=[x509.UniformResourceIdentifier(
                    "http://crl.example.test/direct.crl"
                )],
                relative_name=None,
                reasons=None,
                crl_issuer=None,
            ),
            x509.DistributionPoint(
                full_name=[x509.UniformResourceIdentifier(
                    "http://crl.example.test/delegated.crl"
                )],
                relative_name=None,
                reasons=None,
                crl_issuer=[x509.DirectoryName(issuer_name)],
            ),
        ]
        builder = builder.add_extension(
            x509.CRLDistributionPoints(distribution_points), critical=False
        )
        self.tsa_cert.write_bytes(
            builder.sign(private_key=issuer_key, algorithm=hashes.SHA256()).public_bytes(
                serialization.Encoding.PEM
            )
        )

    def create_unrelated_tsa_certificate(self) -> Path:
        """Create a different-key certificate with the TSA signer's same subject and issuer."""
        key = self.root / "unrelated-tsa.key"
        csr = self.root / "unrelated-tsa.csr"
        certificate = self.root / "unrelated-tsa.pem"
        self._run_openssl(
            "req", "-new", "-newkey", "rsa:2048", "-nodes",
            "-keyout", str(key), "-out", str(csr),
            "-subj", "/CN=HOADF Ephemeral Test TSA",
        )
        self._run_openssl(
            "ca", "-batch", "-notext", "-config", str(self.ca_config),
            "-extensions", "v3_tsa", "-in", str(csr), "-out", str(certificate),
        )
        return certificate

    def revoke_certificate(self, certificate: Path) -> None:
        """Revoke any certificate issued by this fixture CA."""
        self._run_openssl(
            "ca", "-batch", "-config", str(self.ca_config),
            "-revoke", str(certificate),
        )

    def revoke_tsa_certificate(self) -> None:
        """Revoke the TSA signer certificate in the local test CA database."""
        self._run_openssl(
            "ca", "-batch", "-config", str(self.ca_config),
            "-revoke", str(self.tsa_cert),
        )

    def generate_crl(
        self,
        destination: Path | None = None,
        *,
        last_update: str | None = None,
        next_update: str | None = None,
    ) -> Path:
        """Generate a CA-signed CRL, optionally with explicit UTC validity bounds.

        Explicit dates use the OpenSSL YYMMDDHHMMSSZ / YYYYMMDDHHMMSSZ format.
        """
        output = destination or self.root / "tsa-current.crl"
        args = [
            "ca", "-batch", "-config", str(self.ca_config), "-gencrl",
        ]
        if last_update is not None:
            args.extend(["-crl_lastupdate", last_update])
        if next_update is not None:
            args.extend(["-crl_nextupdate", next_update])
        args.extend(["-out", str(output)])
        self._run_openssl(*args)
        return output


def issue_local_rfc3161_timestamp(data: bytes, root: Path) -> tuple[Path, Path, Path]:
    """Issue a response and return response, trusted CA, and TSA certificate paths."""
    tsa = LocalRfc3161TSA(root)
    response = tsa.issue(data)
    return response, tsa.ca_cert, tsa.tsa_cert
