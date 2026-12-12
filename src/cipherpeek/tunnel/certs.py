"""Exit certificate and TLS 1.3 contexts (ARCHITECTURE §6.1, ADR-001).

`make certs` creates a self-signed ECDSA P-256 certificate for the exit plus a SHA-256 fingerprint
file. The client trusts *only* that certificate (it is the sole trust anchor) and, after the
handshake, also checks the peer certificate's fingerprint against the pinned value.
"""

import datetime as dt
import hashlib
import hmac
import ipaddress
import os
import re
import ssl
from dataclasses import dataclass
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

_FINGERPRINT_RE = re.compile(r"^[0-9a-f]{64}$")


class PinMismatchError(Exception):
    """The exit presented a certificate whose fingerprint is not the pinned one."""


@dataclass(frozen=True)
class CertPaths:
    dir: Path

    @property
    def cert(self) -> Path:
        return self.dir / "exit.crt"

    @property
    def key(self) -> Path:
        return self.dir / "exit.key"

    @property
    def fingerprint(self) -> Path:
        return self.dir / "exit.fingerprint"

    def exist(self) -> bool:
        return self.cert.is_file() and self.key.is_file() and self.fingerprint.is_file()


def fingerprint_der(der: bytes) -> str:
    return hashlib.sha256(der).hexdigest()


def read_fingerprint(path: Path) -> str:
    value = path.read_text(encoding="ascii").strip().lower()
    if not _FINGERPRINT_RE.match(value):
        raise ValueError(f"{path}: expected 64 hex characters (SHA-256 of the exit cert)")
    return value


def generate_exit_cert(
    out_dir: Path,
    common_name: str,
    exit_ip: ipaddress.IPv4Address,
    validity_days: int,
    *,
    force: bool = False,
) -> CertPaths:
    """Write exit.key (0600), exit.crt and exit.fingerprint into `out_dir`."""
    paths = CertPaths(out_dir)
    if not force and any(p.exists() for p in (paths.cert, paths.key, paths.fingerprint)):
        raise FileExistsError(f"certificates already exist in {out_dir} (use --force to replace)")
    out_dir.mkdir(parents=True, exist_ok=True)

    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, common_name)])
    now = dt.datetime.now(dt.UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(days=1))
        .not_valid_after(now + dt.timedelta(days=validity_days))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(
            x509.SubjectAlternativeName([x509.DNSName(common_name), x509.IPAddress(exit_ip)]),
            critical=False,
        )
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                content_commitment=False,
                key_encipherment=False,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=False,
                crl_sign=False,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .sign(key, hashes.SHA256())
    )

    key_pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    if force:
        paths.key.unlink(missing_ok=True)
    fd = os.open(paths.key, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as fh:
        fh.write(key_pem)
    paths.cert.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    fp = fingerprint_der(cert.public_bytes(serialization.Encoding.DER))
    paths.fingerprint.write_text(fp + "\n", encoding="ascii")
    return paths


def _tls13_only(ctx: ssl.SSLContext) -> ssl.SSLContext:
    ctx.minimum_version = ssl.TLSVersion.TLSv1_3
    ctx.maximum_version = ssl.TLSVersion.TLSv1_3
    return ctx


def server_context(cert: Path, key: Path) -> ssl.SSLContext:
    ctx = _tls13_only(ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER))
    ctx.load_cert_chain(cert, key)
    ctx.num_tickets = 0  # no session resumption is used, so send no NewSessionTicket records
    return ctx


def client_context(pinned_cert: Path) -> ssl.SSLContext:
    """Trust exactly one certificate: the pinned exit cert. No SNI is sent (we dial an IP)."""
    ctx = _tls13_only(ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT))
    ctx.check_hostname = False  # identity comes from the pinned cert + fingerprint, not a name
    ctx.verify_mode = ssl.CERT_REQUIRED
    ctx.load_verify_locations(cafile=pinned_cert)
    return ctx


def verify_pin(ssl_object: ssl.SSLObject | ssl.SSLSocket, expected: str) -> None:
    der = ssl_object.getpeercert(binary_form=True)
    if not der:
        raise PinMismatchError("exit presented no certificate")
    actual = fingerprint_der(der)
    if not hmac.compare_digest(actual, expected):
        raise PinMismatchError(f"exit certificate fingerprint {actual} is not the pinned one")
    if ssl_object.version() != "TLSv1.3":
        raise PinMismatchError(f"negotiated {ssl_object.version()}, expected TLSv1.3")
