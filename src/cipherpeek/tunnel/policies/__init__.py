"""Shaping policies (ARCHITECTURE §6.3): what one end does to the frames it sends.

A policy turns each real frame into the wire frames that carry it (splitting and padding), and
decides the cover traffic (PAD frames) to send while the tunnel is active. **Invariant:** every
real byte goes out, in order, per stream. Policies may only add padding, PAD frames and delay.

Policies are stateless and shared by every session; randomness comes from the shaper's RNG.
"""

import hashlib
import json
import random
from abc import ABC, abstractmethod

from pydantic import BaseModel

from cipherpeek.tunnel.config import TunnelConfig
from cipherpeek.tunnel.framing import Frame


def config_id(params: BaseModel, algo: int) -> str:
    """DATASET §8: first 8 hex digits of the SHA-256 of the canonical JSON of the mode's parameters
    and its algorithm version. Bump a policy's `ALGO` whenever its behaviour changes, so traffic
    shaped by different code can never share a mode tag (like SEGMENTER/FEATURE versions)."""
    doc = {"algo": algo, "params": params.model_dump(mode="json")}
    canon = json.dumps(doc, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canon.encode()).hexdigest()[:8]


class Policy(ABC):
    mode: int
    ALGO: int = 0  # behaviour version, hashed into config_id (Mode 0 has neither)
    config_id: str | None = None  # None only for Mode 0, which has no parameters
    active_window_s: float | None = None  # how long after real traffic cover traffic may run

    @property
    def mode_tag(self) -> str:
        """The dataset tag of traffic shaped by this policy (`m0`, `m1-<config_id>`)."""
        return "m0" if self.config_id is None else f"m{self.mode}-{self.config_id}"

    @property
    def params(self) -> dict | None:
        """The parameters `config_id` hashes with `ALGO` (`data/defense_configs/<id>.json`)."""
        return None

    @abstractmethod
    def shape(self, frame: Frame) -> list[Frame]:
        """The wire frames that carry `frame`, in order."""

    def cover_gap(self, rng: random.Random) -> float | None:
        """Seconds until the next PAD frame while active; None = this policy sends no cover."""
        return None

    def cover_frame(self, rng: random.Random) -> Frame:
        raise NotImplementedError(f"mode {self.mode} sends no cover traffic")


def build(cfg: TunnelConfig) -> dict[int, Policy]:
    """Every mode this build supports, keyed by mode number. Both ends build the same book from
    the same `configs/tunnel.yaml`, so their config ids agree (checked on every switch)."""
    from cipherpeek.tunnel.policies.mode0 import Mode0Passthrough
    from cipherpeek.tunnel.policies.mode1 import Mode1NaivePadding

    book: list[Policy] = [Mode0Passthrough(), Mode1NaivePadding(cfg.shaping.mode1)]
    return {p.mode: p for p in book}


__all__ = ["Policy", "build", "config_id"]
