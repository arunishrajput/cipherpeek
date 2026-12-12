"""Task 1.5 (ADR-001): on the real tunnelnet link, one frame written by our writer is exactly one
TLS record, and a frame of at most `network.max_shaped_frame` bytes is exactly one TCP segment.
asyncio's SSL transport does not merge frames into a record.

Wire arithmetic (TLS 1.3, 16-byte AEAD tag): a frame of F bytes is sent as a record whose length
field is F + 17 (inner content type + tag), i.e. F + 22 bytes of TCP payload with its 5-byte header.
"""

from stackutil import CFG, Packet, capture_tunnel, compose

from cipherpeek.common.paths import repo_root
from cipherpeek.tunnel.framing import HEADER_LEN

TLS_OVERHEAD = CFG.network.tls_record_overhead_bytes  # 22
RECORD_FIELD_OVERHEAD = TLS_OVERHEAD - 5  # the record header's own 5 bytes aren't in its length
MAX_SHAPED = CFG.network.max_shaped_frame  # 1426
MSS = CFG.network.mss  # 1448
MAX_PAYLOAD = MAX_SHAPED - HEADER_LEN  # largest DATA payload that still fits one segment
FIT = [1, 100, 517, 1000, MAX_PAYLOAD]
ECHO_PORT = 9000
GAP_S = 0.15  # pause between writes so each one is read, framed and sent on its own


def run_probe(sizes: list[int]) -> None:
    script = (repo_root() / "tests" / "integration" / "frame_probe.py").read_bytes()
    args = [str(CFG.client.socks_port), "origin", str(ECHO_PORT), str(GAP_S), *map(str, sizes)]
    compose("exec", "-T", "client", "python", "-", *args, input=script)


def in_order(packets: list[Packet], tcp_lens: list[int]) -> list[Packet]:
    """Find packets with these TCP payload lengths, in this order (other packets may interleave)."""
    found: list[Packet] = []
    it = iter(packets)
    for want in tcp_lens:
        for p in it:
            if p.tcp_len == want:
                found.append(p)
                break
        else:
            got = [p.tcp_len for p in packets]
            raise AssertionError(f"no {want}-byte segment (in order) among {got}")
    return found


def test_each_frame_is_one_tls_record_and_one_tcp_segment() -> None:
    assert MAX_PAYLOAD + HEADER_LEN + TLS_OVERHEAD == MSS  # the budget exactly fills a segment
    with capture_tunnel() as packets:
        run_probe(FIT)
    for up in (True, False):  # browser -> exit, and the echo coming back
        direction = [p for p in packets if p.up is up and p.tcp_len > 0]
        frames = [n + HEADER_LEN for n in FIT]
        matched = in_order(direction, [f + TLS_OVERHEAD for f in frames])
        for packet, frame in zip(matched, frames, strict=True):
            # Exactly one TLS record in the segment, carrying exactly this one frame.
            assert packet.records == [frame + RECORD_FIELD_OVERHEAD], (up, frame, packet)


def test_one_byte_over_the_budget_takes_two_segments() -> None:
    over = MAX_PAYLOAD + 1  # frame of MAX_SHAPED + 1 bytes -> record of MSS + 1 bytes
    with capture_tunnel() as packets:
        run_probe([over])
    for up in (True, False):
        direction = [p for p in packets if p.up is up and p.tcp_len > 0]
        lens = [p.tcp_len for p in direction]
        i = next((k for k in range(len(lens) - 1) if lens[k : k + 2] == [MSS, 1]), None)
        assert i is not None, f"expected a {MSS} + 1 byte split, got {lens}"
        # The record completes in the second segment and still holds exactly one frame.
        assert direction[i + 1].records == [over + HEADER_LEN + RECORD_FIELD_OVERHEAD]
