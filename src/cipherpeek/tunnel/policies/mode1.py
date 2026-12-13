"""Mode 1: naive padding (ARCHITECTURE §6.3).

- Every frame is padded up to the next bucket size. DATA larger than the largest bucket is split
  into chunks first (FIN stays on the last chunk), so one wire frame = one TLS record = one packet.
- While the tunnel is active, PAD frames of a random bucket size go out as a Poisson process at
  `pad_rate_hz` per direction. Mode 1 adds no delay: real frames are written as soon as they exist.
"""

import dataclasses
import random

from cipherpeek.tunnel.config import Mode1Config
from cipherpeek.tunnel.framing import HEADER_LEN, Flags, Frame, FrameType
from cipherpeek.tunnel.policies import Policy, config_id


class Mode1NaivePadding(Policy):
    mode = 1
    ALGO = 1  # bump on any behaviour change (it is part of the config id)

    def __init__(self, cfg: Mode1Config) -> None:
        self.cfg = cfg
        self.buckets = cfg.buckets
        self.config_id = config_id(cfg, self.ALGO)
        self.active_window_s = cfg.active_window_ms / 1000
        self._chunk = self.buckets[-1] - HEADER_LEN  # payload bytes per wire frame, at most

    @property
    def params(self) -> dict:
        return self.cfg.model_dump(mode="json")

    def bucket_for(self, n: int) -> int | None:
        """The smallest bucket that holds an `n`-byte frame (None if none does)."""
        return next((b for b in self.buckets if b >= n), None)

    def _pad(self, f: Frame) -> Frame:
        b = self.bucket_for(f.wire_len)
        if b is None or b == f.wire_len:  # only DATA can be split; nothing else is this large
            return f
        return dataclasses.replace(f, pad_len=b - f.wire_len)

    def shape(self, frame: Frame) -> list[Frame]:
        p = frame.payload
        if frame.type is not FrameType.DATA or len(p) <= self._chunk:
            return [self._pad(frame)]
        n = self._chunk
        pieces = [p[i : i + n] for i in range(0, len(p), n)]
        last, sid = len(pieces) - 1, frame.stream_id
        return [
            self._pad(Frame(FrameType.DATA, sid, piece, frame.flags if i == last else Flags(0)))
            for i, piece in enumerate(pieces)
        ]

    def cover_gap(self, rng: random.Random) -> float:
        return rng.expovariate(self.cfg.pad_rate_hz)

    def cover_frame(self, rng: random.Random) -> Frame:
        return Frame(FrameType.PAD, 0, pad_len=rng.choice(self.buckets) - HEADER_LEN)
