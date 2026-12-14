"""The shaper (ARCHITECTURE §6.3): one per session and end, between the mux and the TLS writer.

Every frame this end sends passes through `send`, which hands it to the current policy and writes
the resulting wire frames at once, in order. Sending is synchronous, so a policy swap
(`set_policy`) always takes effect at a frame boundary.

Cover traffic: while the tunnel is *active* (application data moved within the policy's
`active_window_s`: a stream was opened, or DATA with payload was sent or received), `run` sends
the policy's PAD frames at its random gaps. It is silent when idle, so idle-gap segmentation keeps
working (§9). Teardown (FIN, CLOSE), flow control (WINDOW) and connection-level frames (CONTROL,
PAD) don't count: closing a browser must not start a burst of cover traffic. PAD frames only fill
gaps: one is skipped while the transport still holds unsent bytes, so cover never queues behind
(or delays) real data.

Shaping delay: the time a real frame waits beyond Mode 0 behaviour. Modes 0 and 1 never hold a
frame back, so it stays 0.

**Slotted policies (Mode 2, ARCHITECTURE §6.6).** The policy gives each session an *endpoint*
(`policy.endpoint(role)`, a `cipherpeek.tunnel.morphing.SlotScheduler` inside). `send` queues the
frame there instead of writing it, and `run` becomes the slot timer: at each slot start it writes
that slot's cells, each one `write_cell` (one TLS record). Every frame received is reported to the
endpoint (`on_received`: page-load quiet time, the client's trie view). The time each frame waited
is reported through `account_delay`. Switching away from a slotted policy writes everything still
queued at once, in order, through the new policy (nothing is dropped or reordered); switching
between two slotted policies moves the queue to the new endpoint with its arrival times.
"""

import asyncio
import contextlib
import random
import time
from collections.abc import Callable
from typing import Any

from cipherpeek.tunnel.framing import Frame, FrameType
from cipherpeek.tunnel.policies import Policy

WriteFn = Callable[[Frame], None]
WriteCellFn = Callable[[tuple[Frame, ...]], None]
DelayFn = Callable[[float, int], None]  # (seconds held in total, frames)
_OPENING = frozenset({FrameType.OPEN, FrameType.OPEN_OK})


def is_activity(frame: Frame) -> bool:
    """Does this frame move application data (or open a stream for it)?"""
    return frame.type in _OPENING or (frame.type is FrameType.DATA and bool(frame.payload))


class Shaper:
    def __init__(
        self,
        write: WriteFn,
        policy: Policy,
        rng: random.Random,
        can_send_cover: Callable[[], bool] = lambda: True,
        clock: Callable[[], float] = time.monotonic,
        *,
        role: str = "client",
        write_cell: WriteCellFn | None = None,
        account_delay: DelayFn | None = None,
    ) -> None:
        self._write = write
        self._write_cell = write_cell or self._write_each
        self._account_delay = account_delay or (lambda held_s, frames: None)
        self._policy = policy
        self._rng = rng
        self._can_send_cover = can_send_cover
        self._clock = clock
        self._role = role
        self._last_real = -float("inf")
        self._wake = asyncio.Event()  # set by a policy swap, or by activity while awaited
        self._awaiting_activity = False
        self.cover_sent = 0
        self.cover_skipped = 0
        self.endpoint: Any = policy.endpoint(role) if policy.slotted else None

    def _write_each(self, frames: tuple[Frame, ...]) -> None:
        for f in frames:
            self._write(f)

    @property
    def policy(self) -> Policy:
        return self._policy

    def set_policy(self, policy: Policy) -> None:
        """Swap the policy now. Frames a slotted policy still holds move to the new one."""
        old = self.endpoint
        self._policy = policy
        self.endpoint = policy.endpoint(self._role) if policy.slotted else None
        if old is not None:
            queued = old.drain()
            now = self._clock()
            if self.endpoint is not None:
                for t, frame in queued:
                    self.endpoint.sched.enqueue(frame, t)
            else:
                self._account_delay(sum(now - t for t, _ in queued), len(queued))
                for _, frame in queued:
                    for wire in policy.shape(frame):
                        self._write(wire)
        self._wake.set()

    def send(self, frame: Frame) -> None:
        """Write one frame now, shaped by the current policy (raises if the session is gone).
        A slotted policy queues it for its next cells instead."""
        ep = self.endpoint
        if ep is not None:
            idle = ep.next_deadline() is None
            ep.enqueue(frame, self._clock())
            if idle:
                self._wake.set()  # the slot timer may have a deadline now
        else:
            for wire in self._policy.shape(frame):
                self._write(wire)
        if is_activity(frame):
            self.note_activity()

    def on_received(self, frame: Frame) -> None:
        """Every frame the peer sent (after decoding), in order."""
        if self.endpoint is not None:
            self.endpoint.on_received(frame, self._clock())

    def on_template(self, msg: Any) -> bool:
        """Mode 2 at the exit: follow the client's template (False = not for this policy)."""
        ep = self.endpoint
        if ep is None or not hasattr(ep, "on_template"):
            return False
        ok = bool(ep.on_template(msg, self._clock()))
        self._wake.set()
        return ok

    def note_activity(self) -> None:
        """Application data went out or came in (`is_activity`)."""
        self._last_real = self._clock()
        if self._awaiting_activity:  # only then: Mode 0 must not wake the loop on every frame
            self._wake.set()

    def active(self) -> bool:
        window = self._policy.active_window_s
        return window is not None and self._clock() - self._last_real <= window

    async def _sleep_until_woken(self, *, on_activity: bool) -> None:
        self._wake.clear()
        self._awaiting_activity = on_activity
        try:
            await self._wake.wait()
        finally:
            self._awaiting_activity = False

    async def _run_slots(self, ep: Any) -> None:
        """The slot timer of a slotted policy, until the policy changes."""
        while self.endpoint is ep:
            deadline = ep.next_deadline()
            if deadline is None:
                await self._sleep_until_woken(on_activity=False)
                continue
            wait = deadline - self._clock()
            if wait > 0:
                self._wake.clear()
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(self._wake.wait(), wait)
                continue
            for cell in ep.tick(self._clock()):
                self._write_cell(cell.frames)
                if cell.delays:
                    self._account_delay(sum(cell.delays), len(cell.delays))

    async def run(self) -> None:
        """Cover traffic (or the slot timer) until cancelled or the session closes."""
        with contextlib.suppress(ConnectionError, OSError):
            while True:
                if self.endpoint is not None:
                    await self._run_slots(self.endpoint)
                    continue
                policy = self._policy
                if policy.active_window_s is None:  # no cover in this mode: wait for a switch
                    await self._sleep_until_woken(on_activity=False)
                    continue
                if not self.active():
                    await self._sleep_until_woken(on_activity=True)
                    continue
                gap = policy.cover_gap(self._rng)
                if gap is None:
                    await self._sleep_until_woken(on_activity=False)
                    continue
                await asyncio.sleep(gap)
                if self._policy is not policy or not self.active():
                    continue
                if not self._can_send_cover():
                    self.cover_skipped += 1
                    continue
                self._write(policy.cover_frame(self._rng))
                self.cover_sent += 1
