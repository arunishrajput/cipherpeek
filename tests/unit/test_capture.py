"""Task 2.2: capture iface detection, the tshark line parser and the async source (with fake
tcpdump/tshark processes, so no capture privileges are needed)."""

import asyncio
import sys
from ipaddress import IPv4Network

import pytest

from cipherpeek.capture.config import CaptureConfig
from cipherpeek.capture.iface import IfaceNotFound, iface_for_subnet
from cipherpeek.capture.tshark import (
    TSHARK_FIELDS,
    CaptureError,
    CaptureStats,
    LineParser,
    TsharkSource,
    redact,
    tcpdump_argv,
    tshark_argv,
)
from cipherpeek.common.config import load_yaml
from cipherpeek.common.schema import IN, OUT, PacketEvent

CFG = CaptureConfig.model_validate(load_yaml("observer")["capture"])
CLIENT, EXIT = str(CFG.client_ip), str(CFG.exit_ip)

# Captured from the client container (docs: P2 session); eth1 routes 10.77.0.0/24.
ROUTES = """\
Iface\tDestination\tGateway \tFlags\tRefCnt\tUse\tMetric\tMask\t\tMTU\tWindow\tIRTT
eth0\t00000000\t010014AC\t0003\t0\t0\t0\t00000000\t0\t0\t0
eth1\t00004D0A\t00000000\t0001\t0\t0\t0\t00FFFFFF\t0\t0\t0
eth0\t000014AC\t00000000\t0001\t0\t0\t0\t0000FFFF\t0\t0\t0
"""


def test_iface_for_subnet_finds_tunnelnet() -> None:
    assert iface_for_subnet(IPv4Network("10.77.0.0/24"), ROUTES) == "eth1"
    assert iface_for_subnet(IPv4Network("172.20.0.0/16"), ROUTES) == "eth0"


def test_iface_for_subnet_requires_exact_match() -> None:
    with pytest.raises(IfaceNotFound):
        iface_for_subnet(IPv4Network("10.77.0.0/16"), ROUTES)
    with pytest.raises(IfaceNotFound):
        iface_for_subnet(IPv4Network("10.77.0.0/24"), ROUTES.splitlines()[0])


def test_commands_match_architecture() -> None:
    d = tcpdump_argv(CFG, "eth1")
    assert d[0] == "tcpdump"
    assert d[d.index("-i") + 1] == "eth1"
    assert d[d.index("-s") + 1] == "96"
    assert d[d.index("-B") + 1] == str(CFG.kernel_buffer_mib * 1024)
    assert "--immediate-mode" in d and "-U" in d  # no block timeout, no output buffering
    assert d[d.index("-w") + 1] == "-"  # stream to the pipe: no capture file on disk
    assert d[-1] == f"tcp and host {EXIT} and port {CFG.tunnel_port}"
    t = tshark_argv()
    assert t[:3] == ["tshark", "-r", "-"]
    assert [t[i + 1] for i, a in enumerate(t) if a == "-e"] == list(TSHARK_FIELDS)
    assert TSHARK_FIELDS == ("frame.time_epoch", "ip.src", "tcp.len")


def parse(lines: list[str]) -> tuple[list[PacketEvent], CaptureStats]:
    stats = CaptureStats()
    p = LineParser(CFG, stats)
    return [e for line in lines if (e := p(line)) is not None], stats


def test_parser_projects_to_packet_events() -> None:
    events, stats = parse(
        [
            f"1797139847.130730293,{CLIENT},45\n",
            f"1797139847.140000000,{EXIT},1448\n",
            f"1797139847.150000000,{EXIT},33\n",
        ]
    )
    assert events == [
        PacketEvent(1797139847.130730293, OUT, 45),
        PacketEvent(1797139847.14, IN, 1448),
        PacketEvent(1797139847.15, IN, 33),
    ]
    assert (stats.packets_out, stats.packets_in) == (1, 2)
    assert (stats.bytes_out, stats.bytes_in) == (45, 1481)
    assert stats.last_packet_t == pytest.approx(1797139847.15)


def test_parser_drops_zero_length_and_counts_per_direction() -> None:
    events, stats = parse([f"1.0,{CLIENT},0", f"1.1,{EXIT},0", f"1.2,{EXIT},0", f"1.3,{EXIT},5"])
    assert events == [PacketEvent(1.3, IN, 5)]
    assert (stats.zero_len_out, stats.zero_len_in) == (1, 2)


def test_parser_counts_foreign_and_malformed() -> None:
    events, stats = parse(
        [
            "1.0,192.0.2.7,100",  # neither endpoint
            "garbage",
            "1.0,10.77.0.10",  # too few fields
            f"x,{CLIENT},10",  # bad time
            f"1.0,{CLIENT},ten",  # bad length
            f"1.0,{CLIENT},-3",
            "",
        ]
    )
    assert events == []
    assert stats.foreign == 1
    assert stats.unparsed == 6


def test_packet_events_never_carry_addresses() -> None:
    events, _ = parse([f"1.0,{CLIENT},10", f"2.0,{EXIT},20"])
    for e in events:
        assert CLIENT not in repr(e) and EXIT not in repr(e)


def test_redact_strips_ipv4() -> None:
    assert redact(f"Invalid capture filter: host {EXIT}") == "Invalid capture filter: host <ip>"


# --- the async source with fake processes ------------------------------------------------------


def fake_tcpdump(lines: list[str], *, start: bool = True, linger_s: float = 30.0) -> list[str]:
    """A 'tcpdump' that announces the capture on stderr, prints `lines` on stdout, then waits."""
    body = "".join(lines)
    script = (
        "import sys, time, signal\n"
        "signal.signal(signal.SIGINT, lambda *a: sys.exit(0))\n"
        f"print({'Running as user root'!r}, file=sys.stderr, flush=True)\n"
        + (
            f"print({'tcpdump: listening on fake0'!r}, file=sys.stderr, flush=True)\n"
            if start
            else ""
        )
        + (
            f"print({'bad filter host ' + EXIT!r}, file=sys.stderr, flush=True)\nsys.exit(2)\n"
            if not start
            else ""
        )
        + f"sys.stdout.write({body!r}); sys.stdout.flush()\n"
        f"time.sleep({linger_s})\n"
    )
    return [sys.executable, "-c", script]


# A 'tshark' that passes lines through as they arrive (like `tshark -l`).
CAT = [
    sys.executable,
    "-c",
    "import sys\nfor line in iter(sys.stdin.readline, ''):\n    print(line, end='', flush=True)",
]


async def collect(src: TsharkSource, n: int) -> list[PacketEvent]:
    out: list[PacketEvent] = []
    async for e in src:
        out.append(e)
        if len(out) == n:
            break
    return out


async def test_source_streams_events_and_closes_cleanly() -> None:
    lines = [f"{i}.5,{CLIENT if i % 2 else EXIT},{100 + i}\n" for i in range(1, 11)]
    lines.insert(3, f"3.9,{EXIT},0\n")
    src = TsharkSource(CFG, iface="fake0", argv=(fake_tcpdump(lines), CAT))
    await src.start()
    assert src.capturing
    events = await asyncio.wait_for(collect(src, 10), 5)
    assert [e.length for e in events] == [101 + i for i in range(10)]
    assert src.stats.zero_len_in == 1
    await asyncio.wait_for(src.close(), 10)
    assert not src.capturing and not src.failed


async def test_source_reports_unexpected_end() -> None:
    src = TsharkSource(CFG, iface="fake0", argv=(fake_tcpdump([], linger_s=0), CAT))
    await src.start()
    assert await asyncio.wait_for(collect(src, 1), 5) == []  # iterator ends
    assert src.failed and not src.capturing
    await src.close()


async def test_source_start_failure_is_redacted() -> None:
    src = TsharkSource(CFG, iface="fake0", argv=(fake_tcpdump([], start=False), CAT))
    with pytest.raises(CaptureError) as info:
        await src.start()
    assert "bad filter host <ip>" in str(info.value)
    assert EXIT not in str(info.value)


async def test_source_counts_queue_overflow() -> None:
    cfg = CFG.model_copy(update={"queue_max_events": 3})
    lines = [f"{i}.0,{EXIT},10\n" for i in range(1, 9)]
    src = TsharkSource(cfg, iface="fake0", argv=(fake_tcpdump(lines), CAT))
    await src.start()
    for _ in range(100):  # nobody consumes until the parser has seen all 8 lines
        if src.stats.packets_in == 8:
            break
        await asyncio.sleep(0.02)
    assert src.stats.queue_drops == 5
    assert len(await asyncio.wait_for(collect(src, 3), 5)) == 3
    await src.close()
