"""Mode 2 live (task 9.3 unit tests, ARCHITECTURE §6.6, ADR-017): the slot scheduler and the client
and exit endpoints, without sockets.

- Cells are exactly one cell long, decode with the normal frame decoder, and carry every real
  byte in order (DATA split across cells, FIN on the last piece): add-only, never lossy.
- Each slot sends at least the plan's cells; with the timer on time no frame waits longer than
  the delay budget; the tail is constant-rate and quantized.
- With one-cell frames the live scheduler sends exactly the cells `cipherpeek.morph.engine`
  (the simulator's rules) sends, slot by slot.
- The client routes by destination (template of the site's set from slot 0) or by the trie
  (global schedule, then a decision at `decide_ms`) and tells the exit with CONTROL template;
  the exit follows.
"""

from collections import defaultdict

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from morph_fakes import toy_mode2

from cipherpeek.morph.engine import FORCED, SCHEDULED, TAIL, run_direction
from cipherpeek.tunnel import control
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
from cipherpeek.tunnel.morphing import SlotScheduler

CELL = 1426
SLOT = 0.05


def sched(d: int = 5, tail: int = 2, quantum: int = 8) -> SlotScheduler:
    return SlotScheduler(cell=CELL, slot_s=SLOT, d=d, tail_per_slot=tail, quantum=quantum)


def run(s: SlotScheduler, arrivals: list[tuple[float, Frame]], until: float) -> list:
    """Feed frames at their times and tick at every slot start (the timer on time)."""
    cells = []
    arrivals = sorted(arrivals, key=lambda a: a[0])
    i = 0
    t = 0.0
    while t <= until or s.next_deadline() is not None:
        dl = s.next_deadline()
        nxt = arrivals[i][0] if i < len(arrivals) else None
        if dl is None and nxt is None:
            break
        if nxt is not None and (dl is None or nxt < dl):
            s.enqueue(arrivals[i][1], nxt)
            i += 1
            continue
        t = dl
        cells.extend(s.tick(t))
    return cells


def decode_cells(cells) -> list[Frame]:
    dec = FrameDecoder(16384)
    out = []
    for c in cells:
        out.extend(dec.feed(b"".join(encode(f, 16384) for f in c.frames)))
    return out


def stream_bytes(frames: list[Frame]) -> dict[int, tuple[bytes, bool]]:
    data: dict[int, bytearray] = defaultdict(bytearray)
    fin: dict[int, bool] = defaultdict(bool)
    for f in frames:
        if f.type is FrameType.DATA:
            data[f.stream_id] += f.payload
            fin[f.stream_id] = bool(f.flags & Flags.FIN)
    return {sid: (bytes(b), fin[sid]) for sid, b in data.items()}


stream_frames = st.lists(
    st.tuples(
        st.floats(0, 2.0),
        st.integers(1, 3),
        st.binary(max_size=5000),
        st.booleans(),
    ),
    min_size=1,
    max_size=25,
)


@settings(max_examples=80, deadline=None)
@given(stream_frames, st.lists(st.integers(0, 6), max_size=40))
def test_cells_are_exact_and_carry_every_byte_in_order(items, plan) -> None:
    s = sched()
    s.start(0.0, np.array(plan), number=1, template="t", routed="destination")
    arrivals = []
    expected: dict[int, bytearray] = defaultdict(bytearray)
    for t, sid, payload, fin in sorted(items, key=lambda x: x[0]):
        arrivals.append((t, Frame(FrameType.DATA, sid, payload, Flags.FIN if fin else Flags(0))))
        expected[sid] += payload
    arrivals.append((0.3, Frame(FrameType.WINDOW, 2, encode_window(7))))
    cells = run(s, arrivals, until=3.0)
    assert all(c.wire_len == CELL for c in cells)
    for c in cells:  # padding only on a cell's last frame (or one PAD frame)
        assert all(f.pad_len == 0 for f in c.frames[:-1])
    frames = decode_cells(cells)
    got = stream_bytes(frames)
    for sid, want in expected.items():
        assert got[sid][0] == bytes(want)
    # FIN, if the last frame of a stream had it, is on that stream's last piece
    for sid in expected:
        last = [f for _, f in arrivals if f.type is FrameType.DATA and f.stream_id == sid][-1]
        assert got[sid][1] == bool(last.flags & Flags.FIN)
    windows = [(f.stream_id, f.payload) for f in frames if f.type is FrameType.WINDOW]
    assert windows == [(2, encode_window(7))]
    assert not s.pending


@settings(max_examples=60, deadline=None)
@given(
    st.lists(st.tuples(st.floats(0, 3.0), st.integers(1, 40_000)), min_size=1, max_size=30),
    st.integers(1, 8),
)
def test_no_frame_waits_longer_than_the_delay_budget(items, d) -> None:
    s = sched(d=d)
    s.start(0.0, np.zeros(10, dtype=np.int64), number=1, template="t", routed="destination")
    arrivals = [(t, Frame(FrameType.DATA, 1, b"x" * min(n, 16374))) for t, n in items]
    cells = run(s, arrivals, until=4.0)
    delays = [x for c in cells for x in c.delays]
    assert len(delays) == len(arrivals)
    assert max(delays) <= d * SLOT + 1e-9


def test_with_no_data_the_plan_is_played_exactly_then_idle() -> None:
    s = sched()
    plan = np.array([0, 1, 3, 0, 2])
    s.start(0.0, plan, number=1, template="t", routed="destination")
    cells = run(s, [], until=1.0)
    per_slot = np.bincount([c.slot for c in cells], minlength=len(plan))
    assert per_slot.tolist() == plan.tolist()
    assert all(c.kind == SCHEDULED and c.frames[0].type is FrameType.PAD for c in cells)
    assert s.next_deadline() is None


@settings(max_examples=80, deadline=None)
@given(
    st.lists(st.floats(0, 2.5), min_size=1, max_size=40),
    st.lists(st.integers(0, 4), max_size=50),
    st.integers(1, 6),
    st.integers(1, 3),
    st.integers(1, 8),
)
def test_live_scheduler_matches_the_simulator_engine(times, plan, d, tail, quantum) -> None:
    """One-cell frames (payload = cell − header): the live scheduler and morph.engine send the
    same number and kind of cells in every slot.

    Arrivals exactly on a slot boundary are moved just past it: the engine bins by
    floor(t / slot) and the scheduler compares t with k · slot, and the two float computations
    can put such an arrival in adjacent slots (found in P11 with t = 0.85, slot 0.05). Real
    arrival times are continuous; PROGRESS.md Known issues."""
    times = sorted(t + 1e-6 if abs(t / SLOT - round(t / SLOT)) < 1e-9 else t for t in times)
    s = sched(d=d, tail=tail, quantum=quantum)
    s.start(0.0, np.array(plan, dtype=np.int64), number=1, template="t", routed="destination")
    payload = b"y" * (CELL - HEADER_LEN)
    cells = run(s, [(t, Frame(FrameType.DATA, 1, payload)) for t in times], until=5.0)
    eng = run_direction(
        np.array(times), np.full(len(times), CELL), np.array(plan), SLOT, d, CELL, tail, quantum
    )

    def per_slot(slots, kinds) -> dict[tuple[int, int], int]:
        out: dict[tuple[int, int], int] = defaultdict(int)
        for k, kind in zip(slots, kinds, strict=True):
            out[(int(k), int(kind))] += 1
        return dict(out)

    live = per_slot([c.slot for c in cells], [c.kind for c in cells])
    assert live == per_slot(eng.cell_slot, eng.kind)


def test_tail_after_the_plan_is_quantized() -> None:
    s = sched(tail=2, quantum=8)
    s.start(0.0, np.array([0, 1]), number=1, template="t", routed="destination")
    arrivals = [(0.2 + 0.01 * i, Frame(FrameType.DATA, 1, b"z" * 3000)) for i in range(5)]
    cells = run(s, arrivals, until=2.0)
    tail = [c for c in cells if c.kind in (TAIL, FORCED) and c.slot >= 2]
    assert len(tail) % 8 == 0 and len(tail) > 0
    assert s.next_deadline() is None


def test_a_frame_after_a_long_idle_goes_in_the_next_slot_without_replaying_the_gap() -> None:
    s = sched()
    s.start(0.0, np.array([0, 1]), number=1, template="t", routed="destination")
    run(s, [], until=1.0)
    s.enqueue(Frame(FrameType.WINDOW, 1, encode_window(5)), 600.01)
    assert s.next_deadline() == pytest.approx(600.05)
    cells = s.tick(s.next_deadline())
    assert cells and cells[0].slot == 12001 and cells[0].kind == TAIL


def test_drain_returns_everything_in_order() -> None:
    s = sched()
    frames = [Frame(FrameType.DATA, 1, bytes([i]) * 10) for i in range(5)]
    for i, f in enumerate(frames):
        s.enqueue(f, 0.01 * i)
    assert [f for _, f in s.drain()] == frames and s.load is None


def test_frames_with_padding_or_oversized_control_are_refused() -> None:
    s = sched()
    with pytest.raises(ValueError):
        s.enqueue(Frame(FrameType.PAD, 0, pad_len=5), 0.0)
    with pytest.raises(ValueError):
        s.enqueue(Frame(FrameType.CONTROL, 0, b"x" * 2000), 0.0)


# --- endpoints ----------------------------------------------------------------------------------


def opening(sid: int, host: str = "127.0.0.1") -> Frame:
    return Frame(FrameType.OPEN, sid, encode_open(host, 443))


def templates_in(cells) -> list[control.Template]:
    out = []
    for f in decode_cells(cells):
        if f.type is FrameType.CONTROL:
            msg = control.decode(f.payload)
            if isinstance(msg, control.Template):
                out.append(msg)
    return out


def test_set_for_host_matches_www_and_subdomains() -> None:
    pol = toy_mode2(hosts={"tiny.example": "tiny", "big.example": "big"})
    assert pol.set_for_host("www.tiny.example") == pol.site_set["tiny"]
    assert pol.set_for_host("cdn.big.example") == pol.site_set["big"]
    assert pol.set_for_host("TINY.example.") == pol.site_set["tiny"]
    assert pol.set_for_host("example") is None and pol.set_for_host("other.test") is None
    assert pol.set_for_host(None) is None


def test_client_routes_by_destination_and_the_template_goes_first() -> None:
    pol = toy_mode2(hosts={"127.0.0.1": "tiny"}, new_load_ms=300)
    ep = pol.endpoint("client")
    ep.enqueue(opening(1), 10.0)
    load = ep.sched.load
    assert load.routed == "destination" and load.number == 1
    assert pol.book.template_set[load.template] == pol.site_set["tiny"]
    assert load.plan.tolist() == pol.book.templates[load.template][0].tolist()
    cells = ep.tick(10.0 + 2 * pol.book.params.slot_s)
    frames = [f for f in decode_cells(cells) if f.type is not FrameType.PAD]
    assert frames[0].type is FrameType.CONTROL and frames[1].type is FrameType.OPEN
    (msg,) = templates_in(cells)
    assert (msg.load, msg.template, msg.slot, msg.config_id) == (1, load.template, 0, pol.config_id)
    # a second stream soon after rides the same load; after a quiet gap a new load starts
    ep.enqueue(opening(3), 10.2)
    assert ep.sched.load.number == 1
    run_out = ep.tick(40.0)
    assert run_out and ep.next_deadline() is None
    ep.enqueue(opening(5), 40.5)
    assert ep.sched.load.number == 2 and ep.loads == 2


def test_client_routes_unknown_hosts_by_the_trie_at_the_decision_slot() -> None:
    pol = toy_mode2(hosts={}, new_load_ms=300)
    ep = pol.endpoint("client")
    p = pol.book.params
    ep.enqueue(opening(1, "unknown.test"), 0.0)
    assert ep.sched.load.routed == "trie" and ep.sched.load.awaiting
    assert ep.sched.load.plan.tolist() == pol.book.global_plan[0].tolist()
    ep.on_received(Frame(FrameType.OPEN_OK, 1), 0.08)
    ep.on_received(Frame(FrameType.DATA, 1, b"r" * 1300), 0.15)
    ep.enqueue(Frame(FrameType.DATA, 1, b"q" * 400), 0.2)
    cells = ep.tick(p.decide_ms / 1000)  # through the decision slot
    msgs = templates_in(cells)
    assert [m.slot for m in msgs] == [0, p.k_decide]
    decided = msgs[1].template
    assert decided in pol.book.templates and not ep.sched.load.awaiting
    assert ep.sched.load.plan.tolist() == pol.book.plan(decided, 0, True).tolist()
    last = [c for c in cells if c.slot == p.k_decide][0]
    first = next(f for f in last.frames if f.type is not FrameType.PAD)
    assert first.type is FrameType.CONTROL  # the decision leads its slot


def test_exit_follows_the_clients_template() -> None:
    pol = toy_mode2()
    ex = pol.endpoint("exit")
    tid = "s1p0"

    def msg(load: int, template: str, slot: int = 0, cid: str | None = None) -> control.Template:
        return control.Template(
            load=load, config_id=cid or pol.config_id, template=template, slot=slot
        )

    assert ex.on_template(msg(1, tid), 5.0)
    assert ex.sched.load.t0 == 5.0 and ex.sched.load.template == tid
    assert ex.sched.load.plan.tolist() == pol.book.templates[tid][1].tolist()
    # another config's message is not ours; an unknown template is a bug
    assert not ex.on_template(msg(2, tid, cid="ffffffff"), 6.0)
    with pytest.raises(ValueError):
        ex.on_template(msg(2, "s9p9"), 6.0)
    # a trie load: the global schedule, then the decision
    assert ex.on_template(msg(3, "global"), 7.0) and ex.sched.load.awaiting
    k = pol.book.params.k_decide
    assert ex.on_template(msg(3, "s0p1", k), 7.5) and not ex.sched.load.awaiting
    assert ex.sched.load.plan.tolist() == pol.book.plan("s0p1", 1, True).tolist()
    assert not ex.on_template(msg(1, "s0p0", k), 7.6)  # stale: a load no longer played


def test_exit_data_without_a_template_rides_the_tail() -> None:
    pol = toy_mode2()
    ex = pol.endpoint("exit")
    ex.enqueue(Frame(FrameType.DATA, 1, b"a" * 100), 1.0)
    cells = []
    t = 1.0
    while (dl := ex.next_deadline()) is not None:
        t = dl
        cells += ex.tick(t)
    assert cells and all(c.kind in (TAIL, FORCED) for c in cells)
    assert len(cells) % pol.book.params.tail.quantum == 0


def test_points_have_distinct_config_ids_and_both_ends_agree() -> None:
    a, b = toy_mode2(point="a"), toy_mode2(point="a")
    assert a.config_id == b.config_id and a.mode_tag == f"m2-{a.config_id}"
    assert toy_mode2(point="b").config_id != a.config_id
    assert toy_mode2(new_load_ms=999).config_id != a.config_id


def test_data_on_an_old_stream_after_quiet_rides_the_tail_not_a_new_template() -> None:
    """A browser's close burst (TLS close alert = DATA with payload, then FIN) after the quiet gap
    must not start a whole new template."""
    pol = toy_mode2(hosts={"127.0.0.1": "tiny"}, new_load_ms=300)
    ep = pol.endpoint("client")
    ep.enqueue(opening(1), 0.0)
    ep.tick(30.0)  # the template has played out long ago
    ep.enqueue(Frame(FrameType.DATA, 1, b"\x15" * 31), 31.0)  # close_notify on stream 1
    ep.enqueue(Frame(FrameType.DATA, 1, flags=Flags.FIN), 31.0)
    assert ep.loads == 1 and ep.sched.load.number == 1
    cells = []
    while (dl := ep.next_deadline()) is not None:
        cells += ep.tick(dl)
    assert cells and all(c.kind in (TAIL, FORCED) for c in cells)
    assert not templates_in(cells)
