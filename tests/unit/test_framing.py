"""Framing codec (ARCHITECTURE §5): round-trips, incremental decoding, bounds and rejection."""

import struct

import pytest
from hypothesis import given
from hypothesis import strategies as st

from cipherpeek.tunnel.config import TLS_MAX_PLAINTEXT, load_tunnel_config
from cipherpeek.tunnel.framing import (
    HEADER_LEN,
    MAX_HOST_LEN,
    Flags,
    Frame,
    FrameDecoder,
    FrameError,
    FrameType,
    decode_open,
    decode_open_err,
    decode_window,
    encode,
    encode_open,
    encode_open_err,
    encode_window,
)

MAX = TLS_MAX_PLAINTEXT


def raw(ftype: int, flags: int, sid: int, payload: bytes = b"", pad: bytes = b"") -> bytes:
    """Hand-build wire bytes, bypassing the encoder's validation."""
    return struct.pack("!BBIHH", ftype, flags, sid, len(payload), len(pad)) + payload + pad


# One valid example of every frame type.
EXAMPLES = [
    Frame(FrameType.OPEN, 1, encode_open("example.com", 443)),
    Frame(FrameType.OPEN_OK, 1),
    Frame(FrameType.OPEN_ERR, 1, encode_open_err(0x05)),
    Frame(FrameType.DATA, 7, b"hello"),
    Frame(FrameType.DATA, 7, b"", Flags.FIN),
    Frame(FrameType.DATA, 7, b"tail", Flags.FIN, pad_len=3),
    Frame(FrameType.WINDOW, 2**32 - 1, encode_window(65536)),
    Frame(FrameType.CLOSE, 3),
    Frame(FrameType.PAD, 0, pad_len=1000),
    Frame(FrameType.CONTROL, 0, b'{"op":"set_mode","mode":0}'),
]


def test_header_is_10_bytes() -> None:
    assert HEADER_LEN == 10


def test_max_shaped_frame_is_1426_with_repo_config() -> None:
    # Protocol arithmetic (ARCHITECTURE §5): MSS 1448 - TLS 1.3 record overhead 22.
    net = load_tunnel_config().network
    assert net.mss == 1448
    assert net.max_shaped_frame == 1426


@pytest.mark.parametrize("frame", EXAMPLES, ids=lambda f: f"{f.type.name}-{f.flags!r}")
def test_round_trip_every_type(frame: Frame) -> None:
    wire = encode(frame)
    assert len(wire) == frame.wire_len == HEADER_LEN + len(frame.payload) + frame.pad_len
    assert FrameDecoder().feed(wire) == [frame]


def test_byte_at_a_time_feeding_yields_the_same_frames() -> None:
    stream = b"".join(encode(f) for f in EXAMPLES)
    dec = FrameDecoder()
    out: list[Frame] = []
    for i in range(len(stream)):
        out.extend(dec.feed(stream[i : i + 1]))
    assert out == EXAMPLES
    assert dec.buffered == 0


def test_partial_frame_waits_for_more_bytes() -> None:
    wire = encode(Frame(FrameType.DATA, 1, b"x" * 100))
    dec = FrameDecoder()
    assert dec.feed(wire[:5]) == []
    assert dec.feed(wire[5:50]) == []
    assert dec.buffered == 50
    assert len(dec.feed(wire[50:])) == 1


def test_padding_is_zero_filled_and_stripped() -> None:
    frame = Frame(FrameType.DATA, 9, b"abc", pad_len=20)
    wire = encode(frame)
    assert wire[HEADER_LEN + 3 :] == bytes(20)
    (decoded,) = FrameDecoder().feed(wire)
    assert decoded.payload == b"abc"
    assert decoded.pad_len == 20


def test_nonzero_padding_is_rejected() -> None:
    with pytest.raises(FrameError, match="padding"):
        FrameDecoder().feed(raw(FrameType.DATA, 0, 1, b"a", b"\x00\x01"))


def test_payload_and_padding_bounds() -> None:
    # Exactly at the limit is fine, one byte over is not (encoder and decoder agree).
    fits = Frame(FrameType.DATA, 1, b"x" * (MAX - HEADER_LEN - 6), pad_len=6)
    assert fits.wire_len == MAX
    assert FrameDecoder().feed(encode(fits)) == [fits]
    too_big = Frame(FrameType.DATA, 1, b"x" * (MAX - HEADER_LEN), pad_len=1)
    with pytest.raises(FrameError, match="too large"):
        encode(too_big)
    with pytest.raises(FrameError, match="too large"):
        FrameDecoder().feed(raw(FrameType.DATA, 0, 1, b"x" * (MAX - HEADER_LEN), b"\x00"))


def test_smaller_configured_limit_is_enforced() -> None:
    frame = Frame(FrameType.DATA, 1, b"x" * 1417)  # 1427 B > 1426
    with pytest.raises(FrameError, match="too large"):
        encode(frame, max_frame=1426)
    with pytest.raises(FrameError, match="too large"):
        FrameDecoder(max_frame=1426).feed(encode(frame))


def test_oversized_header_rejected_before_body_arrives() -> None:
    header_only = struct.pack("!BBIHH", FrameType.DATA, 0, 1, 65535, 65535)
    with pytest.raises(FrameError, match="too large"):
        FrameDecoder().feed(header_only)


def test_decoder_rejects_limits_above_tls_record() -> None:
    with pytest.raises(ValueError):
        FrameDecoder(max_frame=MAX + 1)


@pytest.mark.parametrize(
    ("wire", "match"),
    [
        (raw(0, 0, 1), "unknown frame type"),
        (raw(99, 0, 1), "unknown frame type"),
        (raw(FrameType.DATA, 0x02, 1, b"x"), "reserved flag"),
        (raw(FrameType.DATA, 0x80, 1, b"x"), "reserved flag"),
        (raw(FrameType.OPEN_OK, Flags.FIN, 1), "FIN"),
        (raw(FrameType.DATA, 0, 0, b"x"), "stream_id"),
        (raw(FrameType.OPEN, 0, 0, encode_open("a", 1)), "stream_id"),
        (raw(FrameType.PAD, 0, 5), "stream_id"),
        (raw(FrameType.CONTROL, 0, 5, b"{}"), "stream_id"),
        (raw(FrameType.PAD, 0, 0, b"x"), "PAD"),
        (raw(FrameType.OPEN, 0, 1, b"\x01\xbb"), "OPEN"),
        (raw(FrameType.OPEN, 0, 1, b"\x00\x00ab"), "port"),
        (raw(FrameType.OPEN_OK, 0, 1, b"x"), "OPEN_OK"),
        (raw(FrameType.OPEN_ERR, 0, 1), "OPEN_ERR"),
        (raw(FrameType.OPEN_ERR, 0, 1, b"\x01\x02"), "OPEN_ERR"),
        (raw(FrameType.WINDOW, 0, 1, b"\x00\x00\x01"), "WINDOW"),
        (raw(FrameType.WINDOW, 0, 1, b"\x00\x00\x00\x00"), "WINDOW"),
        (raw(FrameType.CLOSE, 0, 1, b"x"), "CLOSE"),
    ],
)
def test_malformed_frames_are_rejected(wire: bytes, match: str) -> None:
    with pytest.raises(FrameError, match=match):
        FrameDecoder().feed(wire)


def test_encoder_validates_too() -> None:
    with pytest.raises(FrameError):
        encode(Frame(FrameType.DATA, 0, b"x"))
    with pytest.raises(FrameError):
        encode(Frame(FrameType.CLOSE, 1, flags=Flags.FIN))
    with pytest.raises(FrameError):
        encode(Frame(FrameType.DATA, 2**32, b"x"))
    with pytest.raises(FrameError):
        encode(Frame(FrameType.DATA, 1, b"x", pad_len=-1))


def test_frames_after_an_error_are_not_returned() -> None:
    good = encode(Frame(FrameType.DATA, 1, b"ok"))
    with pytest.raises(FrameError):
        FrameDecoder().feed(good + raw(42, 0, 1))


def test_open_payload_helpers() -> None:
    assert decode_open(encode_open("example.com", 443)) == ("example.com", 443)
    assert decode_open(encode_open("2001:db8::1", 8443)) == ("2001:db8::1", 8443)
    assert decode_open(encode_open("h" * MAX_HOST_LEN, 1)) == ("h" * MAX_HOST_LEN, 1)
    for bad_host in ("", "h" * (MAX_HOST_LEN + 1), "bücher.de"):
        with pytest.raises(FrameError):
            encode_open(bad_host, 443)
    for bad_port in (0, 65536):
        with pytest.raises(FrameError):
            encode_open("example.com", bad_port)


def test_window_and_open_err_helpers() -> None:
    assert decode_window(encode_window(1)) == 1
    assert decode_window(encode_window(2**32 - 1)) == 2**32 - 1
    assert decode_open_err(encode_open_err(0x04)) == 0x04
    for bad in (0, 2**32):
        with pytest.raises(FrameError):
            encode_window(bad)
    for bad in (0, 256):
        with pytest.raises(FrameError):
            encode_open_err(bad)


# --- property tests ---------------------------------------------------------------------------

_stream_ids = st.integers(min_value=1, max_value=2**32 - 1)
_pad = st.integers(min_value=0, max_value=2000)
_hosts = st.text(
    alphabet="abcdefghijklmnopqrstuvwxyz0123456789.-", min_size=1, max_size=MAX_HOST_LEN
)

frames = st.one_of(
    st.builds(
        lambda sid, payload, fin, pad: Frame(
            FrameType.DATA, sid, payload, Flags.FIN if fin else Flags(0), pad
        ),
        _stream_ids,
        st.binary(max_size=3000),
        st.booleans(),
        _pad,
    ),
    st.builds(
        lambda sid, host, port, pad: Frame(
            FrameType.OPEN, sid, encode_open(host, port), pad_len=pad
        ),
        _stream_ids,
        _hosts,
        st.integers(min_value=1, max_value=65535),
        _pad,
    ),
    st.builds(lambda sid, pad: Frame(FrameType.OPEN_OK, sid, pad_len=pad), _stream_ids, _pad),
    st.builds(
        lambda sid, code: Frame(FrameType.OPEN_ERR, sid, encode_open_err(code)),
        _stream_ids,
        st.integers(min_value=1, max_value=255),
    ),
    st.builds(
        lambda sid, n: Frame(FrameType.WINDOW, sid, encode_window(n)),
        _stream_ids,
        st.integers(min_value=1, max_value=2**32 - 1),
    ),
    st.builds(lambda sid: Frame(FrameType.CLOSE, sid), _stream_ids),
    st.builds(lambda pad: Frame(FrameType.PAD, 0, pad_len=pad), _pad),
    st.builds(lambda p: Frame(FrameType.CONTROL, 0, p), st.binary(min_size=1, max_size=500)),
)


@given(st.lists(frames, max_size=20), st.lists(st.integers(min_value=1, max_value=4000)))
def test_property_any_chunking_decodes_to_the_same_frames(
    batch: list[Frame], cuts: list[int]
) -> None:
    stream = b"".join(encode(f) for f in batch)
    dec = FrameDecoder()
    out: list[Frame] = []
    pos = 0
    for size in cuts:
        out.extend(dec.feed(stream[pos : pos + size]))
        pos += size
    out.extend(dec.feed(stream[pos:]))
    assert out == batch
    assert dec.buffered == 0


@given(frames)
def test_property_wire_len_matches_encoding(frame: Frame) -> None:
    assert len(encode(frame)) == frame.wire_len


@given(st.binary(max_size=64))
def test_property_garbage_never_crashes_the_decoder(data: bytes) -> None:
    # Arbitrary bytes either decode to valid frames, wait for more, or raise FrameError.
    try:
        for f in FrameDecoder().feed(data):
            encode(f)  # anything returned must itself be valid
    except FrameError:
        pass
