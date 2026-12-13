"""`cipherpeek observer tail`: print the observer's WebSocket stream (task 2.7, a debug tool).

It shows exactly what any observer client sees: time, direction and length of packets, segment
boundaries, the observer's own predictions (top-3 site guesses or UNKNOWN) and control changes
(model, source, replay item). Nothing else exists on that stream. Each line is tagged with the
message's `source` (live | replay); replayed packet times are virtual (seconds since the replay
started), so they print as seconds rather than a clock time.
"""

import json
import time
from collections.abc import Callable
from typing import Any

import websockets

from cipherpeek.common.schema import OUT

REPLAY = "replay"


def _clock(t: float, source: str | None = None) -> str:
    if source == REPLAY:
        return f"{t:12.3f}"  # virtual seconds since the replay started
    return time.strftime("%H:%M:%S", time.localtime(t)) + f".{int((t % 1) * 1000):03d}"


def _prediction(msg: dict[str, Any]) -> str:
    guesses = " | ".join(f"{g['label']} {g['p']:.2f}" for g in msg["top3"])
    verdict = "UNKNOWN" if msg["unknown"] else f"-> {msg['top3'][0]['label']}"
    lag = msg.get("cutoff_lag_ms")
    extra = f", cutoff +{lag:.0f} ms" if lag is not None else ""
    return (
        f"[{msg['source']}] seg {msg['seg_id']} {msg['stage'].upper():5s} {verdict:16s} "
        f"top-3: {guesses}  (n={msg['n_packets']}, τ {msg['threshold']:.2f}, "
        f"{msg['latency_ms']:.1f} ms, {msg['algo']}{extra})"
    )


def format_message(msg: dict[str, Any], packets: bool) -> list[str]:
    """Human-readable lines for one WS message. With `packets`, one line per packet."""
    kind = msg.get("type")
    src = msg.get("source")
    if kind == "hello":
        line = f"connected: source={msg['source']} segmenter={msg['segmenter_version']}"
        model = msg.get("model")
        return [line + (f" model={'/'.join(model.values())}" if model else "")]
    if kind == "prediction":
        return [_prediction(msg)]
    if kind == "model":
        return [f"model -> {msg['mode_tag']}/{msg['attacker']}/{msg['algo']} (next segment)"]
    if kind == "source":
        return [f"source -> {msg['kind']}"]
    if kind == "replay_item":
        return [f"[replay] item {msg['item'] + 1}/{msg['n_items']} (loop {msg['loop']})"]
    if kind == "segment_start":
        return [f"{_clock(msg['t'], src)} >> segment {msg['seg_id']} start"]
    if kind == "segment_end":
        verdict = "kept" if msg["kept"] else "discarded"
        cap = " CAP" if msg["cap_hit"] else ""
        return [
            f"{_clock(msg['start_t'] + msg['duration_s'], src)} << segment {msg['seg_id']} end: "
            f"{verdict}, {msg['n_packets']} pkts, out {msg['bytes_out']} B, "
            f"in {msg['bytes_in']} B, {msg['duration_s']:.2f} s, {msg['end_reason']}{cap}"
        ]
    if kind == "packets":
        events = msg["events"]
        if packets:
            return [
                f"{_clock(t, src)}    {'out' if d == OUT else ' in'} {n:6d} B" for t, d, n in events
            ]
        n_out = sum(1 for _, d, _ in events if d == OUT)
        size = sum(n for _, _, n in events)
        return [
            f"{_clock(events[-1][0], src)}    {len(events)} pkts "
            f"(out {n_out}, in {len(events) - n_out}, {size} B)"
        ]
    return [json.dumps(msg)]


async def tail(
    url: str, packets: bool, count: int | None, emit: Callable[[str], None] = print
) -> None:
    async with websockets.connect(url) as ws:
        seen = 0
        async for raw in ws:
            for line in format_message(json.loads(raw), packets):
                emit(line)
            seen += 1
            if count is not None and seen >= count:
                return
