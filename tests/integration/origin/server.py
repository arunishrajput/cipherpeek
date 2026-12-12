"""Deterministic test origin for integration tests (compose profile `test`, service `origin`).

Runs inside the stack on egressnet, so tests reach it *through the tunnel* as https://origin/…
without any internet. Content is SHAKE-256 output keyed by name, so tests recompute every expected
hash locally (they import this file by path). Nothing is written to disk except a throwaway
self-signed cert in a temp dir.

  GET  /health            200 "ok"
  GET  /files/<name>      fixed-size files (FILES)
  GET  /slow/<name>       the same bytes, throttled (for mid-transfer disconnect/restart tests)
  GET  /page.html         HTML page that references 20 subresources (ASSETS)
  GET  /assets/<name>     the subresources
  POST /sha256            replies with the sha256 hex digest of the request body
  TCP  :9000              echo (each read is written straight back)
"""

import hashlib
import http.server
import socketserver
import ssl
import tempfile
import threading
import time
from pathlib import Path

HTTPS_PORT = 443
ECHO_PORT = 9000
CHUNK = 64 * 1024
SLOW_DELAY_S = 0.02  # per 64 KiB chunk on /slow/: ~3 MB/s, so a 50 MB file takes ~16 s

MIB = 1024 * 1024
FILES = {
    "1k.bin": 1024,
    "64k.bin": 64 * 1024,
    "1m.bin": MIB,
    "10m.bin": 10 * MIB,
    "50m.bin": 50 * MIB,
}
ASSETS = {f"asset-{i:02d}.bin": 1000 + 7919 * i for i in range(20)}


def content(name: str, size: int) -> bytes:
    return hashlib.shake_256(f"cipherpeek-origin:{name}".encode()).digest(size)


def sha256_of(name: str, size: int) -> str:
    return hashlib.sha256(content(name, size)).hexdigest()


def page_html() -> bytes:
    links = "\n".join(f'<img src="/assets/{name}">' for name in ASSETS)
    return f"<!doctype html><title>origin</title>\n{links}\n".encode()


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    blobs: dict[str, bytes] = {}

    def log_message(self, format: str, *args: object) -> None:  # quiet
        pass

    def handle(self) -> None:
        try:  # the TLS handshake runs here, in the connection's own thread
            self.request.do_handshake()
            super().handle()
        except (OSError, ssl.SSLError):
            pass

    def _send(self, body: bytes, ctype: str = "application/octet-stream", delay: float = 0) -> None:
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        for i in range(0, len(body), CHUNK):
            self.wfile.write(body[i : i + CHUNK])
            if delay:
                time.sleep(delay)

    def do_GET(self) -> None:
        try:
            if self.path == "/health":
                self._send(b"ok", "text/plain")
            elif self.path == "/page.html":
                self._send(page_html(), "text/html")
            elif self.path.startswith(("/files/", "/assets/", "/slow/")):
                name = self.path.rsplit("/", 1)[1]
                blob = self.blobs.get(name)
                if blob is None:
                    self.send_error(404)
                    return
                self._send(blob, delay=SLOW_DELAY_S if self.path.startswith("/slow/") else 0)
            else:
                self.send_error(404)
        except (BrokenPipeError, ConnectionResetError, ssl.SSLError):
            pass  # the client went away mid-response (disconnect tests do this on purpose)

    def do_POST(self) -> None:
        if self.path != "/sha256":
            self.send_error(404)
            return
        remaining = int(self.headers.get("Content-Length", "0"))
        h = hashlib.sha256()
        while remaining:
            data = self.rfile.read(min(CHUNK, remaining))
            if not data:
                return
            h.update(data)
            remaining -= len(data)
        self._send(h.hexdigest().encode(), "text/plain")


class EchoHandler(socketserver.BaseRequestHandler):
    def handle(self) -> None:
        while data := self.request.recv(65536):
            self.request.sendall(data)


class ThreadingTCP(socketserver.ThreadingMixIn, socketserver.TCPServer):
    allow_reuse_address = True
    daemon_threads = True


def self_signed(tmp: Path) -> tuple[Path, Path]:
    import datetime as dt

    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "origin")])
    now = dt.datetime.now(dt.UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(days=1))
        .not_valid_after(now + dt.timedelta(days=30))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName("origin")]), critical=False)
        .sign(key, hashes.SHA256())
    )
    cert_path, key_path = tmp / "origin.crt", tmp / "origin.key"
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    return cert_path, key_path


def main() -> None:
    Handler.blobs = {name: content(name, size) for name, size in {**FILES, **ASSETS}.items()}
    with tempfile.TemporaryDirectory() as tmp:
        cert, key = self_signed(Path(tmp))
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(cert, key)
    https = http.server.ThreadingHTTPServer(("0.0.0.0", HTTPS_PORT), Handler)
    https.daemon_threads = True
    https.socket = ctx.wrap_socket(https.socket, server_side=True, do_handshake_on_connect=False)
    echo = ThreadingTCP(("0.0.0.0", ECHO_PORT), EchoHandler)
    threading.Thread(target=echo.serve_forever, daemon=True).start()
    print(f"origin ready: https :{HTTPS_PORT}, echo :{ECHO_PORT}", flush=True)
    https.serve_forever()


if __name__ == "__main__":
    main()
