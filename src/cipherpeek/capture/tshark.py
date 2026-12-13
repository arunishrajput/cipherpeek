"""Live capture of the tunnel link: tcpdump | tshark -> PacketEvent (ARCHITECTURE §7, ADR-003/005).

    tcpdump -i <tunnel iface> -s 96 -B <KiB> --immediate-mode -U -n -w - \
        "tcp and host <exit> and port <port>"
      | tshark -r - -l -n -Q -T fields -E separator=, -E occurrence=f \
          -e frame.time_epoch -e ip.src -e tcp.len

tcpdump streams pcap into tshark over a pipe, so no capture file is ever written (tshark's own
live capture would leave a temp pcapng in /tmp, ADR-003 P0 note). `--immediate-mode -U` hands each
packet over as soon as it is captured; dumpcap (no immediate mode in 4.0) delivered packets in
libpcap blocks up to 250 ms late, which is too close to the segmenter's tick lag (ADR-003, P2).
Each output line is projected straight to `PacketEvent(t, direction, length)` by `LineParser`. The
source IP is compared with the tunnel endpoints there and then dropped; zero-payload segments are
counted and dropped (ADR-005).
"""

import asyncio
import contextlib
import logging
import os
import re
import signal
import time
from collections.abc import AsyncIterator, Sequence
from dataclasses import asdict, dataclass

from cipherpeek.capture.config import CaptureConfig
from cipherpeek.capture.iface import detect_tunnel_iface
from cipherpeek.common.schema import IN, OUT, PacketEvent

log = logging.getLogger(__name__)

TSHARK_FIELDS = ("frame.time_epoch", "ip.src", "tcp.len")
_IPV4 = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b")
_STARTED = "tcpdump: listening on"
_NOISE = ("Running as user",)  # tshark warns when run as root inside the container


def redact(text: str) -> str:
    """Strip IPv4 addresses from tool messages before they reach a log (THREAT_MODEL §5.8)."""
    return _IPV4.sub("<ip>", text)


def tcpdump_argv(cfg: CaptureConfig, iface: str) -> list[str]:
    return [
        "tcpdump",
        "-i",
        iface,
        "-s",
        str(cfg.snaplen),
        "-B",
        str(cfg.kernel_buffer_mib * 1024),  # KiB
        "--immediate-mode",  # no libpcap block timeout: each packet is delivered at once
        "-U",  # ... and written to the pipe at once
        "-n",
        "-w",
        "-",
        cfg.bpf,
    ]


def tshark_argv() -> list[str]:
    argv = ["tshark", "-r", "-", "-l", "-n", "-Q", "-T", "fields"]
    argv += ["-E", "separator=,", "-E", "occurrence=f"]
    for field in TSHARK_FIELDS:
        argv += ["-e", field]
    return argv


@dataclass
class CaptureStats:
    packets_out: int = 0
    packets_in: int = 0
    bytes_out: int = 0
    bytes_in: int = 0
    zero_len_out: int = 0  # pure ACK/SYN/FIN and keepalive probes, dropped (ADR-005)
    zero_len_in: int = 0
    unparsed: int = 0  # malformed tshark lines
    foreign: int = 0  # source is neither tunnel endpoint (cannot happen with the BPF; counted)
    queue_drops: int = 0  # parsed events lost because the pipeline fell behind
    last_packet_t: float | None = None  # capture time of the last payload-carrying packet

    def as_dict(self) -> dict[str, int | float | None]:
        return asdict(self)


class LineParser:
    """One tshark fields line -> PacketEvent, or None (counted) for anything else.

    This is the only place the tunnel endpoint addresses are used: to turn the source address into
    a direction. They are never returned, stored or logged.
    """

    __slots__ = ("_in_src", "_out_src", "stats")

    def __init__(self, cfg: CaptureConfig, stats: CaptureStats) -> None:
        self._out_src = str(cfg.client_ip)
        self._in_src = str(cfg.exit_ip)
        self.stats = stats

    def __call__(self, line: str) -> PacketEvent | None:
        s = self.stats
        parts = line.rstrip("\r\n").split(",")
        if len(parts) != len(TSHARK_FIELDS):
            s.unparsed += 1
            return None
        ts, src, tcp_len = parts
        if src == self._out_src:
            direction = OUT
        elif src == self._in_src:
            direction = IN
        else:
            s.foreign += 1
            return None
        try:
            t = float(ts)
            length = int(tcp_len)
        except ValueError:
            s.unparsed += 1
            return None
        if length < 0:
            s.unparsed += 1
            return None
        if length == 0:
            if direction == OUT:
                s.zero_len_out += 1
            else:
                s.zero_len_in += 1
            return None
        if direction == OUT:
            s.packets_out += 1
            s.bytes_out += length
        else:
            s.packets_in += 1
            s.bytes_in += length
        s.last_packet_t = t
        return PacketEvent(t, direction, length)


class CaptureError(RuntimeError):
    pass


class TsharkSource:
    """Async iterator of PacketEvent from the live tunnel link.

    Events go through a bounded queue: if the consumer falls behind, new events are dropped and
    counted (`stats.queue_drops`) instead of stalling the capture.
    """

    def __init__(
        self,
        cfg: CaptureConfig,
        *,
        iface: str | None = None,
        argv: tuple[Sequence[str], Sequence[str]] | None = None,  # tests: fake tcpdump/tshark
    ) -> None:
        self.cfg = cfg
        self.iface = iface
        self._argv = argv
        self.stats = CaptureStats()
        self._parse = LineParser(cfg, self.stats)
        self._queue: asyncio.Queue[PacketEvent | None] = asyncio.Queue(cfg.queue_max_events)
        self._procs: list[asyncio.subprocess.Process] = []
        self._tasks: list[asyncio.Task[None]] = []
        self._closing = False
        self.capturing = False
        self.failed = False
        self.started_at: float | None = None

    async def start(self) -> None:
        if self.iface is None:
            self.iface = detect_tunnel_iface(self.cfg.tunnel_subnet)
        dump_argv, shark_argv = self._argv or (tcpdump_argv(self.cfg, self.iface), tshark_argv())
        rfd, wfd = os.pipe()
        try:
            capturer = await asyncio.create_subprocess_exec(
                *dump_argv,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=wfd,
                stderr=asyncio.subprocess.PIPE,
            )
            self._procs.append(capturer)
            tshark = await asyncio.create_subprocess_exec(
                *shark_argv,
                stdin=rfd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            self._procs.append(tshark)
        except OSError:
            await self.close()
            raise
        finally:
            os.close(rfd)
            os.close(wfd)

        assert capturer.stderr and tshark.stdout and tshark.stderr
        try:
            await asyncio.wait_for(self._wait_started(capturer.stderr), self.cfg.start_timeout_s)
        except (TimeoutError, CaptureError) as exc:
            await self.close()
            raise CaptureError(f"capture did not start on {self.iface}: {exc}") from exc
        self.capturing = True
        self.started_at = time.time()
        log.info("capturing on %s (snaplen %d)", self.iface, self.cfg.snaplen)
        self._tasks = [
            asyncio.create_task(self._read_events(tshark.stdout)),
            asyncio.create_task(self._drain_stderr("tcpdump", capturer.stderr)),
            asyncio.create_task(self._drain_stderr("tshark", tshark.stderr)),
        ]

    async def _wait_started(self, stderr: asyncio.StreamReader) -> None:
        seen: list[str] = []
        while raw := await stderr.readline():
            line = raw.decode(errors="replace").strip()
            if line.startswith(_STARTED):
                return
            if line and not line.startswith(_NOISE):
                seen.append(redact(line))
        raise CaptureError("; ".join(seen) or "tcpdump exited")

    async def _read_events(self, stdout: asyncio.StreamReader) -> None:
        parse, queue, stats = self._parse, self._queue, self.stats
        while raw := await stdout.readline():
            event = parse(raw.decode("ascii", errors="replace"))
            if event is None:
                continue
            try:
                queue.put_nowait(event)
            except asyncio.QueueFull:
                stats.queue_drops += 1
        self.capturing = False
        if not self._closing:
            self.failed = True
            log.error("capture ended unexpectedly on %s", self.iface)
        await queue.put(None)

    async def _drain_stderr(self, name: str, stderr: asyncio.StreamReader) -> None:
        while raw := await stderr.readline():
            line = raw.decode(errors="replace").strip()
            if line and not line.startswith(_NOISE):
                # tcpdump's final "N packets captured/received/dropped" summary lands here.
                log.info("%s: %s", name, redact(line))

    async def events(self) -> AsyncIterator[PacketEvent]:
        while (event := await self._queue.get()) is not None:
            yield event

    def __aiter__(self) -> AsyncIterator[PacketEvent]:
        return self.events()

    async def close(self) -> None:
        """Stop tcpdump (tshark then drains its pipe and exits) and wait for both."""
        self._closing = True
        if self._procs and self._procs[0].returncode is None:
            with contextlib.suppress(ProcessLookupError):
                self._procs[0].send_signal(signal.SIGINT)
        for proc in self._procs:
            try:
                await asyncio.wait_for(proc.wait(), self.cfg.stop_timeout_s)
            except TimeoutError:
                with contextlib.suppress(ProcessLookupError):
                    proc.kill()
                await proc.wait()
        if self._tasks:
            done, pending = await asyncio.wait(self._tasks, timeout=self.cfg.stop_timeout_s)
            for task in pending:
                task.cancel()
        self.capturing = False
