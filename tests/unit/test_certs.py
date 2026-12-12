"""Exit certificate generation, TLS 1.3-only contexts and fingerprint pinning."""

import asyncio
import ssl
import stat
from ipaddress import IPv4Address
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding
from typer.testing import CliRunner

from cipherpeek.cli import app
from cipherpeek.tunnel.certs import (
    CertPaths,
    PinMismatchError,
    client_context,
    fingerprint_der,
    generate_exit_cert,
    read_fingerprint,
    server_context,
    verify_pin,
)

# TLS 1.3 suites with a 16-byte AEAD tag: what network.tls_record_overhead_bytes (22) assumes.
TAG16_SUITES = {"TLS_AES_128_GCM_SHA256", "TLS_AES_256_GCM_SHA384", "TLS_CHACHA20_POLY1305_SHA256"}


def make(tmp: Path, name: str = "exit") -> CertPaths:
    return generate_exit_cert(tmp / name, "cipherpeek-exit", IPv4Address("10.77.0.20"), 30)


def test_generates_p256_cert_key_and_fingerprint(tmp_path: Path) -> None:
    p = make(tmp_path)
    assert p.exist()
    assert stat.S_IMODE(p.key.stat().st_mode) == 0o600
    cert = x509.load_pem_x509_certificate(p.cert.read_bytes())
    assert isinstance(cert.public_key(), ec.EllipticCurvePublicKey)
    assert cert.public_key().curve.name == "secp256r1"
    assert cert.subject == cert.issuer  # self-signed
    assert read_fingerprint(p.fingerprint) == fingerprint_der(cert.public_bytes(Encoding.DER))


def test_refuses_to_overwrite_without_force(tmp_path: Path) -> None:
    p = make(tmp_path)
    old = read_fingerprint(p.fingerprint)
    with pytest.raises(FileExistsError):
        make(tmp_path)
    generate_exit_cert(p.dir, "cipherpeek-exit", IPv4Address("10.77.0.20"), 30, force=True)
    assert read_fingerprint(p.fingerprint) != old


def test_bad_fingerprint_file_is_rejected(tmp_path: Path) -> None:
    f = tmp_path / "fp"
    f.write_text("not-a-fingerprint\n")
    with pytest.raises(ValueError):
        read_fingerprint(f)


def test_contexts_are_tls13_only(tmp_path: Path) -> None:
    p = make(tmp_path)
    for ctx in (server_context(p.cert, p.key), client_context(p.cert)):
        assert ctx.minimum_version == ssl.TLSVersion.TLSv1_3
        assert ctx.maximum_version == ssl.TLSVersion.TLSv1_3
    assert client_context(p.cert).verify_mode == ssl.CERT_REQUIRED


async def _handshake(server_ctx: ssl.SSLContext, client_ctx: ssl.SSLContext):
    async def handler(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        await reader.read(1)
        writer.close()

    server = await asyncio.start_server(handler, "127.0.0.1", 0, ssl=server_ctx)
    port = server.sockets[0].getsockname()[1]
    try:
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection("127.0.0.1", port, ssl=client_ctx), 5
        )
        ssl_obj = writer.get_extra_info("ssl_object")
        writer.close()
        return ssl_obj
    finally:
        server.close()


async def test_pinned_handshake_succeeds_with_tls13_and_16_byte_tag(tmp_path: Path) -> None:
    p = make(tmp_path)
    ssl_obj = await _handshake(server_context(p.cert, p.key), client_context(p.cert))
    assert ssl_obj.version() == "TLSv1.3"
    assert ssl_obj.cipher()[0] in TAG16_SUITES
    verify_pin(ssl_obj, read_fingerprint(p.fingerprint))


async def test_wrong_pin_is_rejected(tmp_path: Path) -> None:
    p = make(tmp_path)
    ssl_obj = await _handshake(server_context(p.cert, p.key), client_context(p.cert))
    with pytest.raises(PinMismatchError):
        verify_pin(ssl_obj, "0" * 64)


async def test_client_rejects_an_exit_with_a_different_cert(tmp_path: Path) -> None:
    real, impostor = make(tmp_path, "real"), make(tmp_path, "impostor")
    with pytest.raises(ssl.SSLCertVerificationError):
        await _handshake(server_context(impostor.cert, impostor.key), client_context(real.cert))


async def test_server_rejects_tls12_clients(tmp_path: Path) -> None:
    p = make(tmp_path)
    tls12 = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    tls12.check_hostname = False
    tls12.verify_mode = ssl.CERT_NONE
    tls12.maximum_version = ssl.TLSVersion.TLSv1_2
    with pytest.raises((ssl.SSLError, ConnectionResetError)):
        await _handshake(server_context(p.cert, p.key), tls12)


def test_cli_gen_certs(tmp_path: Path) -> None:
    runner = CliRunner()
    out = tmp_path / "c"
    first = runner.invoke(app, ["tunnel", "gen-certs", "--out", str(out)])
    assert first.exit_code == 0, first.output
    assert CertPaths(out).exist()
    again = runner.invoke(app, ["tunnel", "gen-certs", "--out", str(out)])
    assert again.exit_code == 1
    idempotent = runner.invoke(app, ["tunnel", "gen-certs", "--out", str(out), "--if-missing"])
    assert idempotent.exit_code == 0
