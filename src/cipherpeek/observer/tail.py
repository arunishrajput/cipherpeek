"""`cipherpeek observer tail`: print the observer's WebSocket stream (task 2.7, a debug tool).

It shows exactly what any observer client sees: time, direction and length of packets, and segment
boundaries. Nothing else exists on that stream.
"""

import json
import time
from collections.abc import Callable
from typing import Any

import websockets

from cipherpeek.common.schema import OUT


def _clock(t: float) -> str:
    return time.strftime("%H:%M:%S", time.localtime(t)) + f".{int((t % 1) * 1000):03d}"


def format_message(msg: dict[str, Any], packets: bool) -> list[str]:
    """Human-readable lines for one WS message. With `packets`, one line per packet."""
    kind = msg.get("type")
    if kind == "hello":
        return [f"connected: source={msg['source']} segmenter={msg['segmenter_version']}"]
    if kind == "segment_start":
        return [f"{_clock(msg['t'])} >> segment {msg['seg_id']} start"]
    if kind == "segment_end":
        verdict = "kept" if msg["kept"] else "discarded"
        cap = " CAP" if msg["cap_hit"] else ""
        return [
            f"{_clock(msg['start_t'] + msg['duration_s'])} << segment {msg['seg_id']} end: "
            f"{verdict}, {msg['n_packets']} pkts, out {msg['bytes_out']} B, "
            f"in {msg['bytes_in']} B, {msg['duration_s']:.2f} s, {msg['end_reason']}{cap}"
        ]
    if kind == "packets":
        events = msg["events"]
        if packets:
            return [f"{_clock(t)}    {'out' if d == OUT else ' in'} {n:6d} B" for t, d, n in events]
        n_out = sum(1 for _, d, _ in events if d == OUT)
        size = sum(n for _, _, n in events)
        return [
            f"{_clock(events[-1][0])}    {len(events)} pkts "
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
