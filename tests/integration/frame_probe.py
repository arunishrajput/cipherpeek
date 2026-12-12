"""Frame-size probe, run INSIDE the client container (stdin to `python -`), stdlib only.

Opens one SOCKS5 stream to the origin's TCP echo and sends payloads of known sizes with a pause
after each, so every write becomes exactly one DATA frame upstream (client reads it in one go) and
its echo becomes exactly one DATA frame downstream (the exit reads it in one go). The test then
matches captured tunnel packet sizes against the expected frame sizes.

usage: python - <socks_port> <host> <port> <gap_s> <size> [<size> ...]
"""

import json
import socket
import struct
import sys
import time


def recv_exact(sock: socket.socket, n: int) -> bytes:
    buf = b""
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise ConnectionError(f"EOF after {len(buf)} of {n} bytes")
        buf += chunk
    return buf


def main() -> None:
    socks_port, host, port, gap = (
        int(sys.argv[1]),
        sys.argv[2],
        int(sys.argv[3]),
        float(sys.argv[4]),
    )
    sizes = [int(s) for s in sys.argv[5:]]
    sock = socket.create_connection(("127.0.0.1", socks_port), timeout=30)
    sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    sock.sendall(b"\x05\x01\x00")
    assert recv_exact(sock, 2) == b"\x05\x00"
    name = host.encode()
    sock.sendall(b"\x05\x01\x00\x03" + bytes([len(name)]) + name + struct.pack("!H", port))
    reply = recv_exact(sock, 10)
    assert reply[1] == 0, f"SOCKS reply {reply[1]}"
    time.sleep(gap)
    for i, n in enumerate(sizes):
        payload = bytes([(i * 37 + 11) % 256]) * n
        sock.sendall(payload)
        assert recv_exact(sock, n) == payload
        time.sleep(gap)
    sock.close()
    print(json.dumps({"sent": sizes}))


if __name__ == "__main__":
    main()
