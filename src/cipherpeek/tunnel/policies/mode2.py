"""Mode 2: Chameleon-inspired many-to-many morphing (ARCHITECTURE §6.6, ADR-007, ADR-017).

One `Mode2Morphing` policy per operating point (`configs/mode2_points.yaml`) whose template book
(`artifacts/mode2/templates_<sim_config_id>.json`, `cipherpeek mode2 build`) exists. Policies are
shared by every session; each session's shaper gets its own *endpoint* (`ClientMorpher` or
`ExitMorpher`) around a `SlotScheduler` (`cipherpeek.tunnel.morphing`):

- **Page loads (client).** A frame that can start a load (OPEN, or DATA with payload) starts one
  when the wire has been quiet (no frame sent or received) for `new_load_ms`. Anything sooner
  rides the running template, or the regularized tail once the template has ended.
- **Routing (client, ADR-007 point 6).** The load's first frame names its destination: the OPEN's
  host, or the host its stream was opened to. A host of a site in the book → that site's set → a
  template of the set drawn at random (`Book.pick_in_set`, fresh nonce per load), followed from
  slot 0. Any other host → the global schedule until `decide_ms`, then the radix trie picks the
  template from the client's view of the real traffic so far (`Book.route`).
- **Sync.** The client queues `CONTROL{op:"template", load, config_id, template, slot}` ahead of the
  load's first frame (template "global" for a trie load), and at the decision slot for a trie load.
  CONTROL frames travel in cells like everything else. The exit starts the load's clock when slot
  0's message arrives and plays the template's down row; frames it sends while no template plays
  ride its regularized tail.

Hostnames never leave the client: the host → site → set table is operator-side configuration
(`configs/sites.yaml` + the point's sets) and the template id is a set-and-pool index ("s1p0").
"""

import json
import logging
import secrets
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import numpy as np
from pydantic import BaseModel, ConfigDict

from cipherpeek.common.config import load_yaml
from cipherpeek.common.paths import resolve
from cipherpeek.common.schema import IN, OUT, TRACE_DTYPE
from cipherpeek.morph.build import Book, load_book
from cipherpeek.morph.bursts import prefix_symbols
from cipherpeek.tunnel import control
from cipherpeek.tunnel.config import Mode2LiveConfig, TunnelConfig
from cipherpeek.tunnel.framing import Frame, FrameType, decode_open
from cipherpeek.tunnel.morphing import Cell, Load, SlotScheduler, is_load_start
from cipherpeek.tunnel.policies import Policy, config_id

log = logging.getLogger(__name__)

GLOBAL = "global"  # the template name of the global schedule (trie loads before the decision)
UP, DOWN = 0, 1  # book rows


class Mode2Params(BaseModel):
    """What the Mode 2 policy's config id hashes (with its ALGO): the book (named by its own
    config id, which hashes K, P, D, coverage, the design and the m0 data), the destination
    routing (site → set) and the live-only parameters."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    point: str
    book: str
    sets: tuple[tuple[str, ...], ...]
    cell: int
    new_load_ms: int


class Mode2Morphing(Policy):
    mode = 2
    ALGO = 1  # bump on any behaviour change of the live policy (it is part of the config id)
    slotted = True

    def __init__(
        self,
        point: str,
        book: Book,
        book_id: str,
        sets: list[list[str]],
        hosts: dict[str, str],
        live: Mode2LiveConfig,
        cell: int,
    ) -> None:
        p = book.params
        if len(sets) != len(set(book.template_set.values())) or any(len(s) != p.K for s in sets):
            raise ValueError(f"point {point}: its sets don't match book {book_id} (K={p.K})")
        self.point = point
        self.book = book
        self.book_id = book_id
        self.cell = cell
        self.new_load_s = live.new_load_ms / 1000
        self.site_set = {site: i for i, members in enumerate(sets) for site in members}
        self.hosts = hosts  # host (lower case, no "www.") -> site id, operator-side
        self.cfg = Mode2Params(
            point=point,
            book=book_id,
            sets=tuple(tuple(sorted(s)) for s in sets),
            cell=cell,
            new_load_ms=live.new_load_ms,
        )
        self.config_id = config_id(self.cfg, self.ALGO)

    @property
    def params(self) -> dict:
        return self.cfg.model_dump(mode="json")

    def shape(self, frame: Frame) -> list[Frame]:
        raise RuntimeError("Mode 2 is slotted: frames go through its endpoint, not shape()")

    def endpoint(self, role: str) -> "Mode2Endpoint":
        if role == "client":
            return ClientMorpher(self)
        if role == "exit":
            return ExitMorpher(self)
        raise ValueError(f"unknown role {role!r}")

    def set_for_host(self, host: str | None) -> int | None:
        """The anonymity set of the site `host` belongs to (None: not a site in the book)."""
        if not host:
            return None
        h = host.lower().rstrip(".").removeprefix("www.")
        while True:
            site = self.hosts.get(h)
            if site is not None:
                return self.site_set.get(site)
            if "." not in h:
                return None
            h = h.split(".", 1)[1]  # a subdomain of a site's host belongs to that site

    def plan(self, template: str, row: int, by_trie: bool) -> np.ndarray:
        if template == GLOBAL:
            return self.book.global_plan[row]
        return self.book.plan(template, row, by_trie)


class Mode2Endpoint:
    """One session's Mode 2 state at one end (the shaper drives it)."""

    row: int

    def __init__(self, policy: Mode2Morphing) -> None:
        self.policy = policy
        p = policy.book.params
        self.sched = SlotScheduler(
            cell=policy.cell,
            slot_s=p.slot_s,
            d=p.d,
            tail_per_slot=p.tail_per_slot(self.row),
            quantum=p.tail.quantum,
        )
        self.last_wire = -float("inf")  # last frame sent or received (any type)
        self.loads = 0

    def enqueue(self, frame: Frame, now: float) -> None:
        self.sched.enqueue(frame, now)

    def on_received(self, frame: Frame, now: float) -> None:
        self.last_wire = now

    def next_deadline(self) -> float | None:
        return self.sched.next_deadline()

    def tick(self, now: float) -> list[Cell]:
        cells = self.sched.tick(now)
        if cells:
            self.last_wire = now
        return cells

    def drain(self) -> list[tuple[float, Frame]]:
        return self.sched.drain()

    def status(self) -> dict[str, Any]:
        load = self.sched.load
        return {
            "point": self.policy.point,
            "loads": self.loads,
            "queued_frames": len(self.sched.pending),
            "current": load.view() if load is not None else None,
        }


class ClientMorpher(Mode2Endpoint):
    row = UP

    def __init__(self, policy: Mode2Morphing) -> None:
        super().__init__(policy)
        self._hosts: dict[int, str] = {}  # stream id -> host, from the OPENs this end sent
        self._nonce = ""
        self._view: list[tuple[float, int, int]] = []  # trie loads: (t, direction, bytes)
        self.sched.on_slot = self._on_slot

    def enqueue(self, frame: Frame, now: float) -> None:
        host = None
        if frame.type is FrameType.OPEN:
            host = decode_open(frame.payload)[0]
            self._hosts[frame.stream_id] = host  # kept for the session (a few bytes per stream)
        if is_load_start(frame) and now - self.last_wire >= self.policy.new_load_s:
            self._start_load(frame, host or self._hosts.get(frame.stream_id), now)
        load = self.sched.load
        trie_view = load is not None and load.routed == "trie" and load.awaiting
        if trie_view and frame.type is not FrameType.CONTROL:
            assert load is not None
            self._view.append((now - load.t0, OUT, frame.wire_len))
        self.sched.enqueue(frame, now)

    def on_received(self, frame: Frame, now: float) -> None:
        super().on_received(frame, now)
        load = self.sched.load
        if (
            load is not None
            and load.routed == "trie"
            and load.awaiting
            and frame.type not in (FrameType.PAD, FrameType.CONTROL)
        ):
            self._view.append((now - load.t0, IN, frame.wire_len - frame.pad_len))

    def _start_load(self, frame: Frame, host: str | None, now: float) -> None:
        pol = self.policy
        self.loads += 1
        self._nonce = secrets.token_hex(8)
        set_index = pol.set_for_host(host)
        if set_index is not None:
            template = pol.book.pick_in_set(set_index, self._nonce)
            self.sched.start(
                now,
                pol.plan(template, UP, by_trie=False),
                number=self.loads,
                template=template,
                routed="destination",
            )
        else:
            template = GLOBAL
            self._view = []
            self.sched.start(
                now,
                pol.plan(GLOBAL, UP, by_trie=True),
                number=self.loads,
                template=GLOBAL,
                routed="trie",
                awaiting=True,
            )
        msg = control.Template(load=self.loads, config_id=pol.config_id, template=template, slot=0)
        self.sched.enqueue(control.encode(msg), now)

    def _on_slot(self, load: Load, k: int, start: float) -> None:
        p = self.policy.book.params
        if not (load.routed == "trie" and load.awaiting and k == p.k_decide):
            return
        decide_s = p.decide_ms / 1000
        rows = sorted(v for v in self._view if v[0] < decide_s)
        ev = np.zeros(len(rows), dtype=TRACE_DTYPE)
        for i, (t, direction, n) in enumerate(rows):
            ev[i] = (t, direction, n)
        pp = p.prefix
        key = prefix_symbols(ev, pp.base_bytes, pp.max_bucket, pp.symbols)
        template, _depth = self.policy.book.route(key, self._nonce)
        self.sched.decide(self.policy.plan(template, UP, by_trie=True), template)
        msg = control.Template(
            load=load.number, config_id=self.policy.config_id, template=template, slot=k
        )
        # Goes first in this slot's cells; dated just before the slot so the slot carries it.
        self.sched.push_front(control.encode(msg), start - 1e-6)
        self._view = []


class ExitMorpher(Mode2Endpoint):
    row = DOWN

    def on_template(self, msg: control.Template, now: float) -> bool:
        """Follow the client's template. False = not for this policy (ignored)."""
        pol = self.policy
        if msg.config_id != pol.config_id:
            return False
        if msg.template != GLOBAL and msg.template not in pol.book.templates:
            raise ValueError(f"unknown template {msg.template!r}")
        load = self.sched.load
        if msg.slot == 0:
            self.loads += 1
            by_trie = msg.template == GLOBAL
            self.sched.start(
                now,
                pol.plan(msg.template, DOWN, by_trie=False),
                number=msg.load,
                template=msg.template,
                routed="trie" if by_trie else "destination",
                awaiting=by_trie,
            )
            return True
        if load is not None and load.number == msg.load and load.awaiting:
            self.sched.decide(pol.plan(msg.template, DOWN, by_trie=True), msg.template)
            return True
        return False  # a decision for a load we no longer play


# --- loading -------------------------------------------------------------------------------------


def site_hosts(sites_doc: dict[str, Any]) -> dict[str, str]:
    """host (lower case, without "www.") -> site id for every site in `configs/sites.yaml`."""
    out: dict[str, str] = {}
    for s in [*sites_doc.get("sites", []), *sites_doc.get("spares", [])]:
        hosts = [urlsplit(s["url"]).hostname or "", *s.get("final_hosts", [])]
        for h in hosts:
            if h:
                out[h.lower().removeprefix("www.")] = s["id"]
    return out


def load_policies(
    cfg: TunnelConfig,
    on_missing: Callable[[str], None] | None = None,
) -> list[Mode2Morphing]:
    """A Mode 2 policy for every operating point whose book exists; the primary point first."""
    live = cfg.shaping.mode2
    doc = load_yaml(live.points)
    hosts = site_hosts(load_yaml("sites"))
    primary = doc["primary"]
    names = [primary, *sorted(n for n in doc["points"] if n != primary)]
    out: list[Mode2Morphing] = []
    for name in names:
        point = doc["points"][name]
        path: Path = resolve(live.books_dir) / f"templates_{point['sim_config_id']}.json"
        if not path.is_file():
            (on_missing or log.warning)(f"Mode 2 point {name}: no book at {path}")
            continue
        book_id = json.loads(path.read_text(encoding="utf-8"))["config_id"]
        if book_id != point["sim_config_id"]:
            raise ValueError(f"{path} is book {book_id}, not {point['sim_config_id']}")
        out.append(
            Mode2Morphing(
                name,
                load_book(path),
                book_id,
                point["sets"],
                hosts,
                live,
                cfg.network.max_shaped_frame,
            )
        )
    return out
