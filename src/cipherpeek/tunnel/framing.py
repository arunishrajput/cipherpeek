"""Tunnel framing codec (ARCHITECTURE §5, ADR-001).

Inside the TLS connection both ends exchange typed, length-prefixed frames:

    type u8 | flags u8 | stream_id u32 | payload_len u16 | pad_len u16 | payload | zero padding

All integers are big-endian. Each frame is written to TLS with a single `write()` call, so one
frame becomes one TLS record (verified on the wire by the frame→record integration test).
Hostnames travel only inside OPEN payloads, i.e. only inside TLS.
"""

import struct
from dataclasses import dataclass
from enum import IntEnum, IntFlag

from cipherpeek.tunnel.config import TLS_MAX_PLAINTEXT

_HEADER = struct.Struct("!BBIHH")
HEADER_LEN = _HEADER.size  # 10
_PORT = struct.Struct("!H")
_U32 = struct.Struct("!I")
MAX_STREAM_ID = 2**32 - 1
MAX_FIELD = 0xFFFF  # payload_len and pad_len are u16
MAX_HOST_LEN = 255  # SOCKS5 domain names are length-prefixed by one byte


class FrameType(IntEnum):
    OPEN = 1  # client -> exit: open a stream to host:port (payload: port u16 + ASCII host)
    OPEN_OK = 2  # exit -> client: connected
    OPEN_ERR = 3  # exit -> client: failed (payload: one SOCKS5 reply code)
    DATA = 4  # either way: stream bytes; FIN flag = sender's half-close
    WINDOW = 5  # either way: flow-control credit for a stream (payload: u32 increment)
    CLOSE = 6  # either way: abort the stream
    PAD = 7  # either way: dummy frame, discarded (connection level, padding only)
    CONTROL = 8  # either way: JSON control message (connection level)


class Flags(IntFlag):
    FIN = 0x01


CONNECTION_LEVEL = frozenset({FrameType.PAD, FrameType.CONTROL})  # stream_id must be 0
_KNOWN_FLAGS = int(Flags.FIN)


class FrameError(ValueError):
    """A frame violates the protocol. The tunnel connection carrying it is torn down."""


@dataclass(frozen=True, slots=True)
class Frame:
    type: FrameType
    stream_id: int = 0
    payload: bytes = b""
    flags: Flags = Flags(0)
    pad_len: int = 0

    @property
    def wire_len(self) -> int:
        """Bytes this frame occupies inside TLS (header + payload + padding)."""
        return HEADER_LEN + len(self.payload) + self.pad_len


# --- payload helpers ----------------------------------------------------------------------------


def _check_port(port: int) -> None:
    if not 1 <= port <= 65535:
        raise FrameError(f"OPEN port must be 1..65535, got {port}")


def _check_host(host: bytes) -> None:
    if not 1 <= len(host) <= MAX_HOST_LEN:
        raise FrameError(f"OPEN host must be 1..{MAX_HOST_LEN} bytes")
    if any(b <= 0x20 or b >= 0x7F for b in host):
        raise FrameError("OPEN host must be printable ASCII without spaces")


def encode_open(host: str, port: int) -> bytes:
    _check_port(port)
    try:
        raw = host.encode("ascii")
    except UnicodeEncodeError as exc:
        raise FrameError("OPEN host must be ASCII (IDNA-encoded)") from exc
    _check_host(raw)
    return _PORT.pack(port) + raw


def decode_open(payload: bytes) -> tuple[str, int]:
    if len(payload) < _PORT.size + 1:
        raise FrameError("OPEN payload must be port + host")
    (port,) = _PORT.unpack_from(payload)
    _check_port(port)
    host = payload[_PORT.size :]
    _check_host(host)
    return host.decode("ascii"), port


def encode_window(increment: int) -> bytes:
    if not 1 <= increment <= MAX_STREAM_ID:
        raise FrameError(f"WINDOW increment must be 1..2^32-1, got {increment}")
    return _U32.pack(increment)


def decode_window(payload: bytes) -> int:
    if len(payload) != _U32.size:
        raise FrameError("WINDOW payload must be 4 bytes")
    (increment,) = _U32.unpack(payload)
    if increment == 0:
        raise FrameError("WINDOW increment must be > 0")
    return increment


def encode_open_err(code: int) -> bytes:
    if not 1 <= code <= 255:
        raise FrameError(f"OPEN_ERR code must be 1..255, got {code}")
    return bytes([code])


def decode_open_err(payload: bytes) -> int:
    if len(payload) != 1:
        raise FrameError("OPEN_ERR payload must be 1 byte")
    if payload[0] == 0:
        raise FrameError("OPEN_ERR code must be 1..255")
    return payload[0]


def _empty(name: str):
    def check(payload: bytes) -> None:
        if payload:
            raise FrameError(f"{name} carries no payload")

    return check


def _any(payload: bytes) -> None:
    return None


_PAYLOAD_CHECKS = {
    FrameType.OPEN: decode_open,
    FrameType.OPEN_OK: _empty("OPEN_OK"),
    FrameType.OPEN_ERR: decode_open_err,
    FrameType.DATA: _any,
    FrameType.WINDOW: decode_window,
    FrameType.CLOSE: _empty("CLOSE"),
    FrameType.PAD: _empty("PAD"),
    FrameType.CONTROL: _any,
}


# --- validation, encoding, decoding --------------------------------------------------------------


def _check_header(ftype: int, flags: int, stream_id: int, total: int, max_frame: int) -> FrameType:
    try:
        t = FrameType(ftype)
    except ValueError:
        raise FrameError(f"unknown frame type {ftype}") from None
    if flags & ~_KNOWN_FLAGS:
        raise FrameError(f"reserved flag bits set: {flags:#04x}")
    if flags & Flags.FIN and t is not FrameType.DATA:
        raise FrameError(f"FIN is only allowed on DATA, not {t.name}")
    if not 0 <= stream_id <= MAX_STREAM_ID:
        raise FrameError(f"stream_id out of range: {stream_id}")
    if t in CONNECTION_LEVEL and stream_id != 0:
        raise FrameError(f"{t.name} must use stream_id 0")
    if t not in CONNECTION_LEVEL and stream_id == 0:
        raise FrameError(f"{t.name} needs a nonzero stream_id")
    if total > max_frame:
        raise FrameError(f"frame too large: {total} B > {max_frame} B")
    return t


def validate(frame: Frame, max_frame: int = TLS_MAX_PLAINTEXT) -> None:
    """Raise FrameError unless `frame` is a valid frame of at most `max_frame` bytes."""
    if len(frame.payload) > MAX_FIELD or not 0 <= frame.pad_len <= MAX_FIELD:
        raise FrameError("payload_len and pad_len must fit in 16 bits")
    t = _check_header(frame.type, int(frame.flags), frame.stream_id, frame.wire_len, max_frame)
    _PAYLOAD_CHECKS[t](frame.payload)


def encode(frame: Frame, max_frame: int = TLS_MAX_PLAINTEXT) -> bytes:
    """Serialize one frame. The result must be written to TLS with a single write() call."""
    validate(frame, max_frame)
    header = _HEADER.pack(
        frame.type, int(frame.flags), frame.stream_id, len(frame.payload), frame.pad_len
    )
    return header + frame.payload + bytes(frame.pad_len)


class FrameDecoder:
    """Incremental decoder: feed it bytes as they arrive, get back complete frames.

    Any protocol violation raises FrameError and leaves the decoder unusable: the connection
    must be dropped, since its byte stream can no longer be trusted to be frame-aligned.
    """

    def __init__(self, max_frame: int = TLS_MAX_PLAINTEXT) -> None:
        if not HEADER_LEN <= max_frame <= TLS_MAX_PLAINTEXT:
            raise ValueError(f"max_frame must be {HEADER_LEN}..{TLS_MAX_PLAINTEXT}")
        self._max = max_frame
        self._buf = bytearray()
        self._failed = False

    @property
    def buffered(self) -> int:
        return len(self._buf)

    def feed(self, data: bytes) -> list[Frame]:
        if self._failed:
            raise FrameError("decoder already failed")
        buf = self._buf
        buf += data
        frames: list[Frame] = []
        pos = 0
        try:
            while len(buf) - pos >= HEADER_LEN:
                ftype, flags, sid, plen, padlen = _HEADER.unpack_from(buf, pos)
                total = HEADER_LEN + plen + padlen
                t = _check_header(ftype, flags, sid, total, self._max)  # reject before buffering
                if len(buf) - pos < total:
                    break
                body = pos + HEADER_LEN
                payload = bytes(buf[body : body + plen])
                pad_start = body + plen
                if padlen and buf.count(0, pad_start, pad_start + padlen) != padlen:
                    raise FrameError("padding must be zero bytes")
                _PAYLOAD_CHECKS[t](payload)
                frames.append(Frame(t, sid, payload, Flags(flags), padlen))
                pos += total
        except FrameError:
            self._failed = True
            raise
        del buf[:pos]
        return frames
