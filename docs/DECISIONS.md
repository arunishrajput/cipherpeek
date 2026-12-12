# CipherPeek — Architecture Decision Records

> Format: **Status** (Proposed / Accepted / Superseded / Pending) · Context · Decision · Consequences · Evidence.
> Add new ADRs at the bottom. Never delete one; supersede it instead. Statuses below are as of the planning session (2026-12-12).

---

## ADR-001 — Tunnel transport: TLS 1.3 over a single TCP connection, custom framing
- **Status:** Proposed (to be Accepted in P1 once the frame→record mapping is verified).
- **Context:** Padding and dummy traffic only work inside our own tunnel (brief §5.1). We need typed frames (data / padding / dummy / control), live policy changes, and per-packet size control in shaped modes.
- **Decision:** Python asyncio + stdlib `ssl` (TLS 1.3 only), one connection client→exit, a custom 10-byte frame header (`ARCHITECTURE.md` §5), `TCP_NODELAY` on both ends, and a pinned self-signed exit certificate.
- **Alternatives:** WireGuard (kernel-level, no app framing for padding); QUIC/aioquic (exact packet control, but much more complexity); an SSH tunnel (no padding control); Tor pluggable transports (overkill, off-topic).
- **Consequences:** simple to build and test. Head-of-line blocking is inherent. TCP may coalesce or segment frames, so shaped modes keep frames ≤ 1426 B. **Risk:** asyncio's SSL transport could merge frames into one record, which P1 checks; the fallback is `ssl.SSLObject` + `MemoryBIO`.
- **Evidence:** _P1: link to the frame→record test._

## ADR-002 — Topology: single Mac, Docker Desktop containers for client/exit/observer
- **Status:** Accepted (user decision, 2026-12-12).
- **Context:** There's one demo laptop (macOS, Apple M4 Pro). Captured sizes must reflect a realistic MTU of about 1500 (brief §6.1), but on macOS the host↔container path goes through Docker Desktop's userspace proxy and `lo0`, which distorts sizes.
- **Decision:** The client, exit and observer run as Linux containers on a private internal bridge `tunnelnet` (MTU 1500, offloads off). The observer shares the client's network namespace. The browser, collector, console and ML tooling run on the host. All published ports are bound to `127.0.0.1`.
- **Alternatives:** second laptop at the expo (more realistic link, but two machines and a dependency on the venue LAN); a cloud VPS exit (real WAN link, but costs money and needs the venue network); a UTM Linux VM (the fallback if Docker fails the spike).
- **Consequences:** portable, a one-command stack, and works offline (except the exit's internet access). The client↔exit RTT is near zero; an optional `tc netem` delay can add WAN realism. If a remote exit is added later, it's a config change (exit IP/port) plus the same offload handling.
- **Evidence:** _P0 spike: `results/spike/mtu_offload.json`._

## ADR-003 — Capture method: tshark in the observer container, tunnel 5-tuple only, offloads disabled
- **Status:** Proposed (to be Accepted or Rejected by the P0 spike, finalized in P2).
- **Context:** What we analyse must equal what an external observer on that link would see (brief §13). veth TSO/GSO/GRO can create >MTU "packets" in captures.
- **Decision:** `tshark -i <tunnelnet if> -s 96 -f "tcp and host <exit> and port 8443" -T fields …` → `PacketEvent`. `ethtool -K <if> tso off gso off gro off` on the tunnel interfaces of client **and** exit.
- **Alternatives:** Scapy (slower); a raw AF_PACKET socket (more code); socket stats from the tunnel itself (not what an external observer sees).
- **Consequences:** a simple, robust, battle-tested parser. The container needs NET_RAW/NET_ADMIN.
- **Evidence:** _P0: `results/spike/mtu_offload.json`; P2: max-length integration test._

## ADR-004 — Segmentation: one streaming idle-gap segmenter shared by training and live
- **Status:** Proposed (parameters tuned in P2 with evidence).
- **Context:** Brief §5.5 / §6.4: the live cutoff must exactly match the training cutoff.
- **Decision:** A streaming state machine (start after an idle gap ≥ `idle_gap_s`; end at the next such gap or at the `max_trace_s` / `max_packets` caps; discard below `min_packets`). Batch cutting runs the same machine. Training traces are cut **by the observer itself** through the armed recording API. Initial defaults: 2.0 s / 30 s / 20000 / 50.
- **Consequences:** defenses must stay silent when idle (ARCHITECTURE §6.3), otherwise segmentation breaks. That is a stated limitation. Changing the parameters bumps `SEGMENTER_VERSION` and invalidates the models.
- **Evidence:** _P2: `results/phase2/segmentation_probe.json`._

## ADR-005 — Length semantics: TCP payload bytes; drop zero-payload segments; relative time
- **Status:** Proposed (revisited in P2 with data).
- **Context:** The observer sees full frames. Pure ACKs carry no size information beyond timing and add noise. IP/TCP header sizes are constant.
- **Decision:** `length = tcp.len`, drop segments with `tcp.len == 0`, `direction` ±1 from the tunnel endpoints, `t` relative to the trace's first packet.
- **Consequences:** features reflect tunnel data volume and shape. ACK-timing features are deliberately excluded (if P2 data suggests otherwise, supersede this ADR).
- **Evidence:** _P2._

## ADR-006 — Dashboard stack: FastAPI console on the host + React/Vite/TS static UI
- **Status:** Accepted (planning).
- **Context:** It must look like a polished security product, update live, survive venue Wi-Fi (no CDN), and be built across several sessions by Claude.
- **Decision:** A host-side FastAPI console (aggregates the observer, client and exit; launches judge visits through the shared browser launcher), one WebSocket to the UI, and a React + Vite + TypeScript frontend built to static files served by the console. Canvas waveform; all assets bundled.
- **Alternatives:** no-build vanilla JS + Chart.js (fewer tools, but harder to keep coherent across many sessions); Streamlit (not real-time enough, generic look).
- **Consequences:** needs Node at build time only. `make web` builds `dist/`, and preflight checks that it exists.

## ADR-007 — Mode 2 algorithm (Chameleon-inspired many-to-many morphing)
- **Status:** **Pending**, to be decided in P8 after reading the papers.
- **Known inputs:** Chameleon (Cui et al., arXiv:2608.20160) uses many-to-many randomized morphing toward shared candidates, with **radix-trie-based synchronisation over packet-direction prefixes**, normalized prefix matching and trace mutation for Tor pluggable-transport endpoints. Lightening the Load (Khajavi & Wang, NDSS 2026) uses cluster-based grouping with regularization and supersequences. Our constraints are in brief §5.2: add-only, templates dominate their members, overflow fallback, set-level leakage disclosed, knobs K / P / delay budget, templates built from our own traces.
- **Sketch:** `ARCHITECTURE.md` §6.6.

## ADR-008 — Mode 2 evaluation: offline simulator sweep (SIMULATED) + live validation (LIVE)
- **Status:** Accepted (planning).
- **Context:** A live sweep over K × P × delay budget would need days of collection, and the brief requires a Pareto curve.
- **Decision:** Sweep in an offline simulator applied to recorded m0 traces, with property-tested add-only constraints. Validate the simulator by simulating Mode 1 and comparing with live Mode 1. Then run 2–3 chosen operating points live. Results are always labelled SIMULATED or LIVE, and the sim-vs-live gap is reported.
- **Consequences:** a feasible collection budget and honest labelling. Live results are what the demo claims.

## ADR-009 — Evaluation splits: leave-one-round-out over 5 rounds
- **Status:** Accepted (planning).
- **Context:** Brief §5.4 / §6.7: split by collection round, stratified 5-fold.
- **Decision:** 5 rounds per mode with every site in every round, giving LORO = 5 folds stratified by construction. Hyperparameter search uses inner LORO. Open-world adds a site-disjoint unmonitored split.

## ADR-010 — Data & model storage: gitignored, backed up as GitHub release assets
- **Status:** Accepted (planning).
- **Context:** Thousands of small binary files and re-collections would bloat git, but losing data would be costly.
- **Decision:** `data/` and `artifacts/` are gitignored. Datasets are packed per mode tag into `.tar.zst` + sha256 and uploaded to private-repo releases. Small `results/` JSON/PNG files **are** committed.

## ADR-011 — Browser: Playwright-bundled Chromium, same binary & mode for collection and demo
- **Status:** Proposed (parity checked in P5).
- **Context:** Judges need a visible (headed) browser, while collection is automated. Playwright's default headless mode uses a separate "headless shell" binary whose traffic can differ.
- **Decision:** Use full Chromium (`channel="chromium"`) for both: new headless mode for collection, headed for the demo, with identical flags and prefs through one shared launcher. P5 measures headed-vs-collection parity on held-out visits. If parity is poor, either collect headed or fine-tune (a new ADR).
