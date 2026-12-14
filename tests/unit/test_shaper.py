"""Shaping policies and the shaper (task 7.5 unit tests, ARCHITECTURE §6.3): Mode 0 passes frames
through untouched; Mode 1 emits bucket sizes only and never loses, reorders or alters real data;
cover traffic flows only while active and never queues behind real data."""

import asyncio
import random

import pytest
from hypothesis import given
from hypothesis import strategies as st

from cipherpeek.tunnel import control
from cipherpeek.tunnel.config import Mode1Config, TunnelConfig, load_tunnel_config
from cipherpeek.tunnel.framing import (
    HEADER_LEN,
    Flags,
    Frame,
    FrameDecoder,
    FrameType,
    encode,
    encode_open,
    encode_window,
)
from cipherpeek.tunnel.policies import build, config_id
from cipherpeek.tunnel.policies.mode0 import Mode0Passthrough
from cipherpeek.tunnel.policies.mode1 import Mode1NaivePadding
from cipherpeek.tunnel.shaper import Shaper

CFG = load_tunnel_config()
M1 = Mode1NaivePadding(CFG.shaping.mode1)
MAX_PAYLOAD = CFG.framing.max_frame_bytes - HEADER_LEN

stream_ids = st.integers(min_value=1, max_value=2**32 - 1)
data_frames = st.builds(
    lambda sid, payload, fin: Frame(FrameType.DATA, sid, payload, Flags.FIN if fin else Flags(0)),
    stream_ids,
    st.binary(max_size=MAX_PAYLOAD),
    st.booleans(),
)
other_frames = st.one_of(
    st.builds(lambda sid: Frame(FrameType.OPEN, sid, encode_open("a.example", 443)), stream_ids),
    st.builds(lambda sid: Frame(FrameType.OPEN_OK, sid), stream_ids),
    st.builds(lambda sid: Frame(FrameType.OPEN_ERR, sid, b"\x05"), stream_ids),
    st.builds(
        lambda sid, n: Frame(FrameType.WINDOW, sid, encode_window(n)),
        stream_ids,
        st.integers(1, 2**32 - 1),
    ),
    st.builds(lambda sid: Frame(FrameType.CLOSE, sid), stream_ids),
    st.just(control.encode(control.SetMode(seq=7, mode=1, config_id=M1.config_id))),
)
frames = st.one_of(data_frames, other_frames)


# --- policies ----------------------------------------------------------------------------------


@given(frames)
def test_mode0_is_the_identity(frame: Frame) -> None:
    assert Mode0Passthrough().shape(frame) == [frame]


@given(frames)
def test_mode1_emits_bucket_sizes_only(frame: Frame) -> None:
    out = M1.shape(frame)
    assert out and all(f.wire_len in M1.buckets for f in out)
    for f in out:  # and each is a valid frame that fits one packet
        assert len(encode(f)) == f.wire_len <= CFG.network.max_shaped_frame


@given(frames)
def test_mode1_keeps_every_real_byte_in_order(frame: Frame) -> None:
    out = M1.shape(frame)
    assert {(f.type, f.stream_id) for f in out} == {(frame.type, frame.stream_id)}
    assert b"".join(f.payload for f in out) == frame.payload
    assert [bool(f.flags & Flags.FIN) for f in out] == [False] * (len(out) - 1) + [
        bool(frame.flags & Flags.FIN)
    ]
    # The receiver decodes exactly these frames; padding is verified and stripped.
    decoded = FrameDecoder().feed(b"".join(encode(f) for f in out))
    assert [(f.type, f.stream_id, f.payload, f.flags) for f in decoded] == [
        (f.type, f.stream_id, f.payload, f.flags) for f in out
    ]


def test_mode1_cover_frames_are_pad_frames_of_bucket_size() -> None:
    rng = random.Random(0)
    sizes = {M1.cover_frame(rng).wire_len for _ in range(300)}
    assert sizes == set(M1.buckets)
    f = M1.cover_frame(rng)
    assert f.type is FrameType.PAD and f.stream_id == 0 and f.payload == b""
    # PAD is discarded by the receiver: it decodes to a PAD and nothing else.
    assert [x.type for x in FrameDecoder().feed(encode(f))] == [FrameType.PAD]


def test_mode1_cover_gaps_are_exponential_at_the_configured_rate() -> None:
    rng = random.Random(0)
    gaps = [M1.cover_gap(rng) for _ in range(20_000)]
    mean = sum(gaps) / len(gaps)
    assert mean == pytest.approx(1 / CFG.shaping.mode1.pad_rate_hz, rel=0.03)
    assert min(gaps) >= 0


def test_config_id_is_a_stable_hash_of_the_parameters() -> None:
    assert M1.config_id == config_id(CFG.shaping.mode1, M1.ALGO) and len(M1.config_id) == 8
    other = CFG.shaping.mode1.model_copy(update={"pad_rate_hz": 21.0})
    assert config_id(other, M1.ALGO) != M1.config_id
    assert config_id(CFG.shaping.mode1, M1.ALGO + 1) != M1.config_id  # new code, new tag
    assert M1.mode_tag == f"m1-{M1.config_id}" and Mode0Passthrough().mode_tag == "m0"
    assert Mode1Config.model_validate(M1.params) == CFG.shaping.mode1  # params round-trip


def test_both_ends_build_the_same_policy_book() -> None:
    a, b = build(CFG, mode2=[]), build(load_tunnel_config(), mode2=[])
    assert sorted(a) == [0, 1]
    assert {m: p.config_id for m, p in a.items()} == {m: p.config_id for m, p in b.items()}


@pytest.mark.parametrize("buckets", [(512, 512), (1024, 512), (8, 512), (512, 1427)])
def test_bad_buckets_are_rejected(buckets: tuple[int, ...]) -> None:
    data = CFG.model_dump(mode="json")
    data["shaping"]["mode1"]["buckets"] = list(buckets)
    with pytest.raises(ValueError):
        TunnelConfig.model_validate(data)


# --- the shaper --------------------------------------------------------------------------------


class Clock:
    def __init__(self) -> None:
        self.t = 100.0

    def __call__(self) -> float:
        return self.t


def make(policy=M1, can_send=lambda: True, clock=None) -> tuple[Shaper, list[Frame]]:
    out: list[Frame] = []
    return Shaper(out.append, policy, random.Random(1), can_send, clock or Clock()), out


def test_send_writes_at_once_and_a_swap_applies_from_the_next_frame() -> None:
    shaper, out = make(Mode0Passthrough())
    big = Frame(FrameType.DATA, 3, bytes(5000))
    shaper.send(big)
    assert out == [big]  # Mode 0: unchanged and synchronous (no delay, no queue)
    shaper.set_policy(M1)
    shaper.send(big)
    assert [f.wire_len for f in out[1:]] == [1426, 1426, 1426, 1024]


def test_only_application_data_counts_as_activity() -> None:
    clock = Clock()
    shaper, _ = make(clock=clock)
    shaper.send(control.encode(control.Ack(seq=1, ok=True, mode=1, config_id=M1.config_id)))
    assert not shaper.active()  # a mode switch alone must not start cover traffic
    for teardown in (
        Frame(FrameType.DATA, 1, flags=Flags.FIN),
        Frame(FrameType.CLOSE, 1),
        Frame(FrameType.WINDOW, 1, encode_window(1)),
    ):
        shaper.send(teardown)  # closing a browser must not start a cover burst either
        assert not shaper.active()
    shaper.send(Frame(FrameType.DATA, 1, b"x"))
    assert shaper.active()
    clock.t += M1.active_window_s + 0.01
    assert not shaper.active()


async def test_cover_flows_only_while_active() -> None:
    policy = Mode1NaivePadding(CFG.shaping.mode1.model_copy(update={"pad_rate_hz": 400.0}))
    shaper, out = make(policy, clock=lambda: asyncio.get_running_loop().time())
    task = asyncio.create_task(shaper.run())
    try:
        await asyncio.sleep(0.05)
        assert out == []  # idle: silent
        shaper.note_activity()
        await asyncio.sleep(policy.active_window_s / 2)
        assert out and all(f.type is FrameType.PAD for f in out)
        await asyncio.sleep(policy.active_window_s + 0.05)
        n = len(out)
        await asyncio.sleep(0.1)
        assert len(out) == n  # the window lapsed: silent again
    finally:
        task.cancel()


async def test_cover_never_queues_behind_unsent_data() -> None:
    policy = Mode1NaivePadding(CFG.shaping.mode1.model_copy(update={"pad_rate_hz": 400.0}))
    shaper, out = make(
        policy, can_send=lambda: False, clock=lambda: asyncio.get_running_loop().time()
    )
    task = asyncio.create_task(shaper.run())
    try:
        shaper.note_activity()
        await asyncio.sleep(0.05)
        assert out == [] and shaper.cover_skipped > 0
    finally:
        task.cancel()


async def test_switching_to_mode0_stops_cover_at_once() -> None:
    policy = Mode1NaivePadding(CFG.shaping.mode1.model_copy(update={"pad_rate_hz": 400.0}))
    shaper, out = make(policy, clock=lambda: asyncio.get_running_loop().time())
    task = asyncio.create_task(shaper.run())
    try:
        shaper.note_activity()
        await asyncio.sleep(0.03)
        shaper.set_policy(Mode0Passthrough())
        n = len(out)
        shaper.note_activity()
        await asyncio.sleep(0.05)
        assert n > 0 and len(out) == n
    finally:
        task.cancel()
