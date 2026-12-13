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
frame back, so it stays 0; the counter exists for Mode 2 (P9) and is reported either way.
"""

import asyncio
import contextlib
import random
import time
from collections.abc import Callable

from cipherpeek.tunnel.framing import Frame, FrameType
from cipherpeek.tunnel.policies import Policy

WriteFn = Callable[[Frame], None]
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
    ) -> None:
        self._write = write
        self._policy = policy
        self._rng = rng
        self._can_send_cover = can_send_cover
        self._clock = clock
        self._last_real = -float("inf")
        self._wake = asyncio.Event()  # set by a policy swap, or by activity while awaited
        self._awaiting_activity = False
        self.cover_sent = 0
        self.cover_skipped = 0
        self.delay_s = 0.0

    @property
    def policy(self) -> Policy:
        return self._policy

    def set_policy(self, policy: Policy) -> None:
        self._policy = policy
        self._wake.set()

    def send(self, frame: Frame) -> None:
        """Write one frame now, shaped by the current policy (raises if the session is gone)."""
        for wire in self._policy.shape(frame):
            self._write(wire)
        if is_activity(frame):
            self.note_activity()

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

    async def run(self) -> None:
        """Cover traffic until cancelled or the session closes."""
        with contextlib.suppress(ConnectionError, OSError):
            while True:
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
