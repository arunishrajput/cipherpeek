# CipherPeek — Architecture

> **Status:** planning baseline (2026-12-12). Every phase updates the sections it touches. Items marked **(P#)** are finalized in that phase; items marked **(ADR-xxx)** have their rationale in `DECISIONS.md`.
> No measured numbers appear here. Values like "1448" are protocol arithmetic or configurable defaults, not results.

## 1. Principles
1. **The threat model is structural.** The observer's code can't see forbidden fields, because they are never handed to it (see `THREAT_MODEL.md`).
2. **One code path** for training and live use: the same capture, the same segmenter and the same feature extractor.
3. **Defenses only add.** Padding, dummy frames and delay are allowed. Dropping or reordering real data is not.
4. **Vertical slices.** Mode 0 works end to end (browser → tunnel → capture → features → prediction → UI) before Modes 1 and 2 are built.
5. **Honest numbers.** Everything shown comes from files in `results/` with provenance.
6. **Boring tech.** Python asyncio, TLS 1.3, Docker Compose, FastAPI. Nothing exotic unless an ADR justifies it.

## 2. Deployment topology (ADR-002)

Everything runs on one MacBook. The client tunnel, exit and observer are Linux containers in Docker Desktop's VM. The browser, collector, console (dashboard) and ML tooling run on the macOS host.

```
┌──────────────────────────── macOS host ─────────────────────────────────────┐
│                                                                              │
│  Playwright Chromium (collector / judge demo)                                │
│        │ SOCKS5 127.0.0.1:1080   (local hop — NOT the observed link)         │
│        ▼                                                                     │
│  ┌ console (FastAPI :8080) ── serves dashboard UI to a normal browser tab ┐  │
│  │  talks to 127.0.0.1:7001 (client ctl) · :7002 (observer) · :7003 (exit)│  │
│  └────────────────────────────────────────────────────────────────────────┘  │
│  collector · train · eval · report   (uv run cipherpeek …)                   │
└────────┬─────────────────────────────────────────────────────────────────────┘
         │ Docker Desktop port forwarding (127.0.0.1 only)
┌────────▼──────────────────── Docker Desktop Linux VM ────────────────────────┐
│ ┌───────────── shared network namespace "client" ─────────────┐              │
│ │ client  : SOCKS5 :1080 · control API :7001 · mux · shaper   │              │
│ │ observer: tcpdump on tunnel iface only · API/WS :7002       │              │
│ │   if(frontnet)                    if(tunnelnet) 10.77.0.10  │              │
│ └──────────────────────────────────────────┬──────────────────┘              │
│                                            │ ONE TLS 1.3 / TCP connection    │
│                  tunnelnet: internal bridge, MTU 1500,  ◄── THE OBSERVED LINK │
│                  TSO/GSO/GRO disabled on both ends                            │
│ ┌──────────────────────────────────────────▼──────────────────┐              │
│ │ exit 10.77.0.20 : tunnel :8443 · stats API :7003 · shaper   │──egressnet──► Internet
│ └─────────────────────────────────────────────────────────────┘              │
│ (test profile) origin: local HTTPS test server on egressnet                   │
└──────────────────────────────────────────────────────────────────────────────┘
```

**Why the client must be in a container.** On macOS, traffic between the host and a container goes through Docker Desktop's userspace proxy and the host's `lo0` (MTU 16 KB), and gets re-segmented. Packet sizes captured there would be meaningless (brief §6.1). Putting the client and exit on a real Linux bridge with MTU 1500, and turning offloads off, makes captured sizes match what a real on-path observer would see. The **Phase 0 spike** proves this works. If it fails, the fallback is a UTM Linux VM (`SETUP.md` §6).

**Optional WAN realism:** a `tc netem` delay on the client's tunnel interface (`configs/tunnel.yaml: netem_delay_ms`, default off). If enabled, it must be the same for training and the demo.

## 3. Components

| Component | Runs where | Package / entrypoint | Responsibility |
|---|---|---|---|
| **client** | container | `cipherpeek.tunnel.client` · `cipherpeek tunnel client` | SOCKS5 server, stream mux over one TLS connection, client-side shaper, control API (mode, counters) |
| **exit** | container | `cipherpeek.tunnel.exit` · `cipherpeek tunnel exit` | TLS server, demux, real TCP connections to sites (DNS resolved here), exit-side shaper (downstream), stats API |
| **observer** | container (shares client netns) | `cipherpeek.capture` + `cipherpeek.observer` · `cipherpeek observer serve` | Capture the tunnel link → `PacketEvent` → segmenter → features → model → predictions over WS; recording API for the collector; replay source |
| **console** | host | `cipherpeek.console` · `cipherpeek console serve` | Dashboard backend: aggregates observer, client and exit; serves the UI; mode/attacker switching; launches judge visits |
| **dashboard UI** | host browser | `dashboard/web` (React + Vite + TS) | SOC-style live console (§14) |
| **collector** | host | `cipherpeek.collector` · `cipherpeek collect …` | Clean-profile automated browsing through the tunnel, labelled and validated traces, index |
| **ML / eval** | host | `cipherpeek.features`, `.models`, `.eval` · `cipherpeek train/eval/report` | Feature extraction, training, registry, experiments, plots, write-up |
| **origin** (tests) | container, `test` profile | nginx or Python HTTPS server | Deterministic pages for integration tests (no internet needed) |

One base image is used for client, exit and observer (and the test origin), each with a different command. It's built from `deploy/docker/base.Dockerfile`: python:3.12-slim + tshark + tcpdump + ethtool + iproute2 + iperf3 + the package, installed from `uv.lock` into `/app/.venv`. The build context is the repo root with an allowlist `.dockerignore`, so `certs/`, `data/` and `.venv` can never enter the image. The client and exit start through `scripts/net/entrypoint.sh`, which turns offloads off on the tunnelnet interface (found by subnet) and refuses to start if it can't.

## 4. Networks & ports

| Network | Type | Members | Purpose |
|---|---|---|---|
| `tunnelnet` | internal bridge, MTU 1500, subnet `10.77.0.0/24` | client `.10`, exit `.20` | **The observed link.** Carries only the tunnel connection. |
| `frontnet` | bridge | client (+ observer via shared netns) | Publishes ports to the host (Docker Desktop needs a non-internal network) |
| `egressnet` | bridge | exit (+ origin in tests) | Exit's internet access; publishes the exit stats port. The test `origin` (HTTPS :443, TCP echo :9000) is reachable through the tunnel as `origin` |

| Port | Listener | Published to host | Notes |
|---|---|---|---|
| 1080 | client SOCKS5 | `127.0.0.1:1080` | Browser → client (local hop, not observed) |
| 7001 | client control API | `127.0.0.1:7001` | mode, status, counters |
| 7002 | observer API + WS | `127.0.0.1:7002` | Declared on the `client` service because the observer uses `network_mode: service:client` |
| 7003 | exit stats API | `127.0.0.1:7003` | Out of band: **never** sent over the tunnel |
| 8443 | exit tunnel listener | not published | tunnelnet only |
| 8080 | console (host process) | n/a | Dashboard |

All published ports bind to `127.0.0.1` only.

## 5. Tunnel framing protocol (P1 — final, ADR-001)

The transport is **one TLS 1.3 connection over TCP** from client to exit, with `TCP_NODELAY` and TCP keepalive (`keepalive.*`) on both ends. The exit presents a self-signed ECDSA P-256 certificate. The client trusts only that certificate and re-checks its SHA-256 fingerprint after the handshake (`cipherpeek.tunnel.certs`). The client dials an IP, so no SNI is sent, and the exit sends no session tickets. Inside TLS runs a stream of typed, length-prefixed, big-endian frames (`cipherpeek.tunnel.framing`):

| Field | Size | Meaning |
|---|---|---|
| `type` | 1 B | see below |
| `flags` | 1 B | `FIN` = 0x01 (half-close, DATA only); reserved bits must be 0 |
| `stream_id` | 4 B | 0 = connection-level (PAD, CONTROL); every other type needs a nonzero id |
| `payload_len` | 2 B | bytes of real payload |
| `pad_len` | 2 B | bytes of zero padding after the payload (verified and stripped by the receiver) |
| payload | `payload_len` | |
| padding | `pad_len` | zeros |

Header = 10 B. Frame types (final):

| Type | Value | Direction | Payload |
|---|---|---|---|
| `OPEN` | 1 | client → exit | port (u16) + host (ASCII, 1–255 B: DNS name or IP literal). Hostnames travel **only inside TLS** |
| `OPEN_OK` | 2 | exit → client | empty |
| `OPEN_ERR` | 3 | exit → client | 1 B SOCKS5 reply code (1–255) |
| `DATA` | 4 | both | stream bytes; `FIN` marks the sender's half-close (the payload may then be empty) |
| `WINDOW` | 5 | both | u32 flow-control credit increment, > 0 (§5.1) |
| `CLOSE` | 6 | both | empty; aborts the stream |
| `PAD` | 7 | both | empty payload, padding only: a dummy frame, discarded |
| `CONTROL` | 8 | both | JSON (mode sync in P7, template id in P9); ignored in P1 |

**Validation.** The encoder and the decoder apply the same rules. Each of the following is a protocol error, and the receiver drops the whole session (over TLS it can only mean a bug):
- an unknown type or reserved flag bits;
- `FIN` on anything other than DATA;
- a wrong `stream_id` for the type, or a malformed payload;
- non-zero padding;
- a frame larger than `framing.max_frame_bytes` (16 384, the TLS record plaintext limit). Oversized frames are rejected from the header alone.

**Frame-size budget.** With MTU 1500, MSS = 1500 − 20 (IP) − 20 (TCP) − 12 (TCP timestamps) = **1448 B**. A TLS 1.3 record adds 5 B header + 1 B inner content type + 16 B AEAD tag = 22 B. So the largest frame that fits in one segment is **1426 B** (`network.max_shaped_frame`, computed from `configs/tunnel.yaml`), leaving 1416 B for payload + padding. Shaped modes (1 and 2) emit frames ≤ this budget so that one frame = one record = one packet. Mode 0 uses frames up to 16 384 B, which TCP segments naturally.
**Verified in P1** (`tests/integration/test_frame_record.py`, on tunnelnet):
- Each frame the session writes is exactly **one TLS record** (record length field = frame + 17).
- Frames ≤ 1426 B are exactly **one TCP segment** (frame + 22 B of TCP payload) in both directions. A 1427 B frame splits 1448 + 1.
- asyncio's SSL transport calls `SSL_write` once per `write()`, so the `ssl.SSLObject` + `MemoryBIO` fallback was not needed. `Session.send` is the single write path, and it writes each frame with one `write()`.
- Under congestion TCP itself may put several records in one segment (records are never merged). Shaped modes pace their frames (P7).

### 5.1 Flow control (P1 decision: per-stream credit, not read-pausing)
- Every stream has its own credit in each direction. A sender may have at most `flow.initial_window_bytes` (512 KiB) of DATA payload unacknowledged. The receiver returns credit with `WINDOW` once it has written `flow.window_update_ratio` (½) of the window to its local socket. Padding and non-DATA frames use no credit.
- **Why not read-pausing:** all streams share one TCP connection. Pausing the tunnel reader while one local socket is slow (a stalled tab, a paused video) would stall *every* stream. With credits the tunnel reader never blocks, per-stream buffering is bounded by the window, and backpressure reaches the slow site through its own TCP connection. Test: `tests/unit/test_tunnel_loopback.py::test_stalled_stream_does_not_block_others`.
- A peer that exceeds its window, or sends DATA after FIN, gets that stream closed with `CLOSE`.
- `WINDOW` frames are small frames on the observed link, like HTTP/2 `WINDOW_UPDATE`. They are part of Mode 0 traffic, identically in training and live use.
- Head-of-line blocking at the TCP level is inherent to one connection and accepted (ADR-001).

### 5.2 Stream lifecycle
- `OPEN` → `OPEN_OK` | `OPEN_ERR`. The client sends the SOCKS5 reply only after that, so the browser's bytes never race the open.
- A local EOF sends `DATA+FIN`. A received FIN half-closes the local socket once buffered data has been written. The stream ends cleanly when both directions have sent FIN.
- A local socket error, a `CLOSE` or a protocol violation aborts the stream. The side that saw the error sends `CLOSE`.
- Frames for unknown (already closed) stream ids are ignored. Tunnel loss aborts every stream on both ends.

## 6. Tunnel internals

### 6.1 Client (P1)
- **SOCKS5:** no auth, `CONNECT` only, ATYP domain/IPv4/IPv6. Domain names are forwarded in `OPEN` frames, so DNS resolution happens at the exit. Error replies:
  - `BIND` and `UDP ASSOCIATE` → 0x07 (which also keeps QUIC out of the tunnel); an unknown ATYP → 0x08; no acceptable auth method → 0xFF.
  - Connect failures at the exit come back as SOCKS codes: refused 0x05, DNS failure or timeout 0x04, network unreachable 0x03, anything else 0x01.
  - If the tunnel isn't up within `client.tunnel_wait_s`, the reply is 0x01.
- **Mux:** one persistent tunnel connection, and stream ids are allocated by the client.
  - On tunnel loss, open streams are aborted (the browser sees a reset) and the client reconnects with jittered exponential backoff (`client.reconnect_initial_s` → `reconnect_max_s`).
  - `GET /health` returns 503 until the tunnel is up, so a healthy compose `client` means "tunnel established".
- **Pinned exit certificate:** SHA-256 fingerprint in `certs/exit.fingerprint`, self-signed ECDSA P-256, generated by `make certs`. The client container mounts only `exit.crt` + `exit.fingerprint`, never the key.

### 6.2 Exit (P1)
- TLS server on `network.exit_ip:8443` only (tunnelnet, never egressnet). `OPEN` → `asyncio.open_connection` with happy-eyeballs fallback and `exit.connect_timeout_s` → `OPEN_OK`/`OPEN_ERR`, then pumps data both ways with half-close and per-stream credit (§5.1).
- Neither end logs hostnames above DEBUG; INFO logs carry only session and connection events. Verified after the P1 live browser smoke: 0 hostname matches in the client and exit logs.

### 6.3 Shaping engine (P7 — final, ADR-016)
Both ends have a **shaper** (`cipherpeek.tunnel.shaper`) per session, between the mux and the TLS writer. Each end shapes the direction it sends (client: up; exit: down):

```
mux (real frames) ──► Shaper.send ──► policy.shape(frame) → wire frames ──► TLS writer ──► TCP
                       Shaper.run (cover): policy.cover_gap / cover_frame while active
              policy: Mode0Passthrough | Mode1NaivePadding | Mode2Morphing (slotted, §6.6)
```
- **Sending is synchronous.** `Session.send_nowait` → `Shaper.send` writes every wire frame at once, in order, so a policy swap always lands on a frame boundary. The policy decides the wire frame sizes (padding, splitting) and the cover traffic (PAD frames).
- **Slotted policies (Mode 2, P9).** `Shaper.send` queues the frame in the session's Mode 2 endpoint instead, and `Shaper.run` becomes the slot timer that writes each slot's cells, one `Session._write_cell` (one TLS record) per cell. Every received frame is reported to the endpoint (`on_received`). Switching away from Mode 2 writes everything still queued at once, in order, through the new policy (§6.6, ADR-017).
- **Invariant:** all real bytes go out, in order, per stream. Policies may only add padding, PAD frames and delay. Property tests: `tests/unit/test_shaper.py`.
- **Activity rule:** an end is *active* for `active_window_ms` after application data moved (OPEN/OPEN_OK, or DATA with payload, sent or received). Teardown (FIN, CLOSE), WINDOW, CONTROL and PAD don't count. Cover traffic runs only while active, so it stops ≤ `active_window_ms` after the last data and idle-gap segmentation keeps working (§9). This is a deliberate, documented limitation.
- **Cover only fills gaps:** a PAD frame is skipped while the TLS transport holds unsent bytes (`cover_skipped`).
- **Mode 0** (`Mode0Passthrough`) is the identity: P1–P6 frames, unchanged. Evidence: `results/phase7/mode0_regression.json`, the same test-origin workload before and after the refactor, with a KS distance rule fixed before the post capture (pass).
- **Mode 1** (`Mode1NaivePadding`, `configs/tunnel.yaml` → `shaping.mode1`):
  - every frame is padded to the next bucket (512 / 1024 / 1426 B);
  - DATA above the top bucket is split into ≤ 1416 B payload chunks (FIN on the last);
  - PAD frames of a random bucket size follow a Poisson process at `pad_rate_hz` (20) per direction while active;
  - no delay.
  - On the wire every TLS record is a bucket. Packets are too unless TCP merges queued records under congestion (ADR-016; measured share in `results/phase7/mode1_size_hist.json`).
- **Config id and mode tag:** `config_id` = first 8 hex of sha256 of `{algo, params}` (the policy's `ALGO` + its YAML section); mode tag `m<mode>-<config_id>` (P7: `m1-62992b9a`). Both ends build the same policy book from the same `configs/tunnel.yaml`.
- **Randomness** comes from `random.SystemRandom` (unseeded on purpose); tests inject a seeded RNG.
- **Mode 2** (P8 design, P9 live): see §6.6.

### 6.4 Control & live mode switching (P7 — final, ADR-016)
- `PUT /mode {mode, config_id?}` on the client control API (`config_id` picks a variant of the mode, i.e. a Mode 2 operating point; none = the mode's default, P9):
  1. swaps the client's policy immediately;
  2. sends `CONTROL {"op":"set_mode","seq","mode","config_id"}` (`cipherpeek.tunnel.control`);
  3. waits for `CONTROL {"op":"ack","seq","ok","mode","config_id","error"}`.
- The exit applies the request only if it supports the mode and its own config id matches. It then acks in the new mode (the ack is already shaped by it). Otherwise it refuses (`unsupported_mode` | `config_mismatch`), keeps its mode, and the client reverts.
- Responses: 200 = both ends switched; 409 = unavailable or refused; 504 = no ack within `shaping.control_ack_timeout_s` (the client keeps the mode and re-syncs on reconnect).
- **Sessions start in Mode 0 at both ends.** On (re)connect the client sends its mode before anything else on the new session.
- Open streams are never interrupted, and neither the browser nor the tunnel is restarted. Tests:
  - `tests/unit/test_tunnel_modes.py`: switching six times during a 24 MB in-process download, a config mismatch, re-sync after an exit restart;
  - `tests/integration/test_mode_switching.py`: 0→1→0 eight times during a 50 MB download over tunnelnet, byte-exact, no reconnect.
- `GET /status`: `mode` (= `mode_client`), `mode_exit`, `config_id`, `mode_tag`, `synced`, `supported_modes` (`[0, 1, 2]` when the Mode 2 books exist), `variants` (every policy with a config id: mode, tag, Mode 2 point, default), `shaping.cover_sent/skipped`, and `mode2` (operator-side: point, loads, the current load's template, routing, slot, cells by kind, max hold). Exit `GET /stats`: `modes` (the mode tag per session), `mode_switches`, `shaping`, `mode2` (per session).
- A malformed or unexpected CONTROL message is a protocol error, so the session is dropped.

### 6.5 Counters & overhead (P7 — final)
- The client sees **every** frame in both directions after decryption, so it can count everything itself.
  - Both ends keep cumulative counters per direction (`up` = client→exit, `down` = exit→client): `*_real` (header + payload of non-PAD frames), `*_wire` (every frame byte), `*_pad` (padding inside real frames), `*_dummy` (whole PAD frames), `*_frames`, `*_delay_ms` and `*_held` (P9: frames held back by a slotted policy).
  - `wire = real + pad + dummy`, so Mode 0 has `wire == real` by construction (unit + integration tests).
  - Counts are frame (TLS plaintext) bytes; each record adds 22 B on the wire (§5).
  - Served at client `GET /counters` and `/status`, and at exit `GET /stats`.
- **Shaping delay:** each end counts the time its shaper holds frames it sends (`up_delay_ms` at the client, `down_delay_ms` at the exit), summed over the frames it held (`*_held`). It is 0 in Modes 0 and 1, which never hold a frame. The total for a visit is client up + exit down: the collector stores it as `shaping_delay_ms` (and `shaping_held_frames`), and the console's TO gauge shows the mean hold per frame (Δdelay ÷ Δheld) in Mode 2.
- **BO_live** = (wire − real) / real over both directions between a visit's launch and close (EXPERIMENTS §3.4). It counts padding and PAD frames. The extra chunk headers from splitting count as real. Offline BO from the traces (Exp 2) includes everything.
- Offline BO/TO come from stored traces and page-load times (`cipherpeek eval exp2` → `results/exp2/overhead_m1.json`).

### 6.6 Mode 2 — Chameleon-inspired morphing (P8 design, ADR-007; live in P9, ADR-017)
**Name:** Chameleon-inspired many-to-many morphing with radix-trie template synchronisation, adapted from Tor pluggable transports to our HTTPS tunnel (`RESEARCH.md` §4).

- **Cells.** Every Mode 2 frame is a cell: a 1426 B frame, i.e. a 1448 B TLS record and one full TCP segment (`configs/mode2.yaml` `cell_wire`). The observer sees equal-size packets only.
- **Slot schedules.** Each end keeps a slot clock (`slot_ms`, 50) from the page load's start, the first real data after idle. At each slot start it writes `max(plan[k], forced)` cells for its own direction (client: up, exit: down), filled first-in first-out with queued real bytes and padded otherwise (`cipherpeek.morph.engine`):
  - **forced** cells carry queued bytes that would otherwise wait longer than the delay budget D. That is the accounted overflow, and no real byte waits longer than D;
  - after the plan ends, any further real data runs on the **regularized tail**: `tail.rate_hz` cells per second per direction, then padding up to a multiple of `tail.quantum` cells;
  - an end keeps playing its template to the end even after its real data is done (full-template morphing).
- **Demand.** A trace's demand in slot k is ceil(bytes of the previous D/slot slots / (D/slot × cell)) (`cipherpeek.morph.bursts.demand`). Sending at least that many cells every slot meets the deadline D.
- **Anonymity sets** (`artifacts/mode2/sets_K<k>.json`, `results/exp3_sim/sets.json`). This is the exhaustive minimum over equal partitions of the 12 monitored sites of the mean relative padding of each set's template, costed at `sets.delay_ms` / `sets.quantile` (`cipherpeek.morph.sets`, `cipherpeek mode2 sets`).
- **Templates** (`artifacts/mode2/templates_<config_id>.json`, `cipherpeek mode2 build`):
  - In each set, every member's traces are dealt at random (seeded) into P subsets.
  - Template `s<set>p<p>` is the per-slot `quantile` of the demand of its subset, per direction, from slot 0. It is shared by all K sites of the set (many-to-many).
  - The book also holds the global schedule and the trie keys, and carries set indices only, never site names.
  - `config_id` = sha256 of {algo, params, m0 data hash}, so a book is named by what made it.
- **Routing** (user decision 2026-12-14, ADR-007 point 6):
  - **destination**: for a site in the book, the client takes that site's set (it knows the destination from SOCKS; never on the wire) and draws a template of the set at random. Both ends follow the template from slot 0;
  - **trie** (the fallback for sites not in the book): every such load follows the global schedule (the per-slot quantile over all sites) until `decide_ms`. Then the client looks up its view of the real traffic so far in the **radix trie** (`cipherpeek.morph.trie`):
    - the key is direction runs normalized to `direction × (1 + log2 byte bucket)`;
    - lookup takes the deepest node with ≥ `min_support` training traces;
    - the template is drawn in proportion to its support there, seeded by (seed, session nonce).
- **Sync (P9, as built).** The client queues `CONTROL{op:"template", load, config_id, template, slot}` ahead of the load's first frame (slot 0; `global` for a trie load) and, for a trie load, first in the decision slot. The exit starts its clock for the load when slot 0's message arrives and plays the template's down row; anything it sends while no template plays rides its regularized tail.
- **Knobs:** K (set size), P (templates per set), D (delay budget), template coverage `quantile`. They are swept offline (SIMULATED, `cipherpeek eval exp3-sim` → `results/exp3_sim/pareto.{json,png}`). Validity of the simulator: Mode 1 simulated vs live (`results/exp3_sim/sim_validity.json`).
- **Operating points** (`configs/mode2_points.yaml`, rule in EXPERIMENTS §4): **primary K3-P2-D500-q1** (the knee; the user's choice for P9 and Act 3), plus K2-P4-D500-q0.9 (lowest BO) and K6-P4-D500-q1 (most private within 500 ms). Their books are `artifacts/mode2/templates_273e37b1.json`, `…78c3e045.json` and `…4611ba0e.json`, and P9's mode tags will be `m2-<config_id>`. The numbers are in ADR-007's evidence.
- **As built (P9, ADR-017; `cipherpeek.tunnel.morphing`, `cipherpeek.tunnel.policies.mode2`):**
  - **Cells:** one TLS record of exactly 1426 B of frames, packed first in, first out (DATA split across cells with FIN on its last piece; the cell's last frame carries the leftover bytes as padding; an empty cell is one PAD frame). On the wire every Mode 2 packet is 1448 B (`tests/integration/test_mode_switching.py`).
  - **Slot scheduler:** `morph.engine`'s rules on the live clock (frames available to a slot if queued before it started; plan cells, then forced cells while the oldest frame has waited since slot k − d; tail and quantum). A property test checks slot-by-slot equality with the engine (`tests/unit/test_morphing.py`).
  - **Page loads:** only a new stream (OPEN) after `shaping.mode2.new_load_ms` (2500) of wire quiet starts a load; data on old streams (e.g. the browser's close burst) rides the template or the tail.
  - **Routing:** the first OPEN's host → site (`configs/sites.yaml` URL host, `final_hosts`, subdomains) → the point's set → `Book.pick_in_set` with a fresh `secrets` nonce; other hosts: global schedule + trie at `decide_ms` from the client's view (own real up frames + real down frames received), decided once.
  - **Points:** every point of `configs/mode2_points.yaml` with a book in `artifacts/mode2/` (mounted read-only into the client and exit) loads at start; `PUT /mode {"mode":2}` = the primary, `{"mode":2,"config_id":…}` = another, live. Tags: **`m2-794bb4c0`** (primary K3-P2-D500-q1), `m2-8a00befa` (K2-P4-D500-q0.9), `m2-3425320e` (K6-P4-D500-q1).
  - **Caps:** loads drawing the largest primary template (`s3p0`, ~21 200 cells) are cut by the observer at 20 000 packets and kept flagged `cap_hit` (unchanged segmenter, ADR-017 point 9).
  - Templates last up to ~25.6 s on the wire (full-template morphing), so a judge visit lasts at least that long.
- **What leaks (measured, `THREAT_MODEL.md` §7):** the template, and so the set; forced cells, which mirror the site's own excess traffic; and the tail. Simulated, within-set accuracy was ≈ 1/K; LIVE it is higher where a site's traffic outgrows its template (`results/exp3/metrics.json`, ADR-017 evidence). We report set-level and within-set accuracy for every point.

## 7. Capture path (P2 — final, ADR-003, ADR-005)
- The observer container shares the client's network namespace (`network_mode: service:client`) and captures on the **tunnelnet interface only**, found by subnet in `/proc/net/route` (`cipherpeek.capture.iface`). Its root filesystem is read-only, `/tmp` is a RAM tmpfs and the only writable mount is `data/`, so a capture file can't be persisted anywhere.
- Pipeline (`cipherpeek.capture.tshark`, config `configs/observer.yaml` → `capture`):
  ```
  tcpdump -i <tunnel_if> -s 96 -B <KiB> --immediate-mode -U -n -w - "tcp and host 10.77.0.20 and port 8443"
    | tshark -r - -l -n -Q -T fields -E separator=, -E occurrence=f -e frame.time_epoch -e ip.src -e tcp.len
  ```
  tcpdump streams pcap into tshark over a pipe, so nothing is written to disk. `--immediate-mode -U` hands every packet over as soon as it is captured. The plan's original `dumpcap` has no immediate mode in 4.0, and its libpcap block timeout delayed packets by up to 250 ms (ADR-003, P2 amendment). tcpdump drops root privileges to its own user after opening the interface.
- `LineParser` turns `ip.src` into a direction at once: client → exit = **+1** (outgoing), exit → client = **−1** (incoming). It is the only code that holds the endpoint addresses, it isn't exported, and the address string never leaves it. Lines from any other source are counted (`foreign`) and dropped. Tool messages are stripped of IPv4 addresses before they are logged.
- `length` = **TCP payload bytes** of the segment. Zero-payload segments (pure ACK/SYN/FIN, keepalive probes) are counted per direction (`zero_len_out/in`) and dropped (ADR-005).
- Output: an async iterator of `PacketEvent(t, direction, length)`, fed through a bounded queue (`queue_max_events`). If the pipeline falls behind, new events are dropped and counted (`queue_drops`) rather than stalling the capture. **`PacketEvent` is the only type that crosses the capture boundary.**
- A snaplen of 96 B means payload bytes are never even copied into the capture process.
- Offloads (TSO/GSO/GRO) are disabled on the tunnel interfaces of both client and exit (`scripts/net/disable_offloads.sh`, NET_ADMIN), so lengths match wire packets. Checked by the P0 spike and by `tests/integration/test_observer.py` (max length = one MSS during a 10 MB download).
- The service reports the capture-to-pipeline lag (`/status` → `pipeline_lag_s`: wall clock at consume minus kernel capture time). If the capture process dies, the observer exits non-zero and Compose restarts it (`restart: on-failure`).

## 8. Trace schema & storage (P2 — final)
- **`PacketEvent`** (`cipherpeek.common.schema`): frozen, slotted dataclass with exactly `t: float`, `direction: int` (±1) and `length: int` (> 0). `__post_init__` rejects anything else.
- **Trace array:** a numpy structured array of `TRACE_DTYPE`, which has exactly `TRACE_COLUMNS = ("t", "direction", "length")`. `to_trace(events)` makes `t` relative to the first event.
- **Trace file:** one Parquet file (zstd) per trace with **exactly three non-null columns, in this order**:

  | column | dtype | meaning |
  |---|---|---|
  | `t` | float64 | seconds since the trace's first packet (first row = 0.0, non-decreasing) |
  | `direction` | int8 | +1 outgoing (client→exit), −1 incoming |
  | `length` | int32 | TCP payload bytes (> 0) |

- `cipherpeek.common.tracestore` is the only reader/writer. `write_trace`/`read_trace` validate the schema and values in both directions and refuse extra, missing, reordered, mistyped or null columns. Writes are atomic (temp file in the same directory, then rename).
- **Path:** `data/<area>/<env>/<mode_tag>/<round_id>/<trace_id>.parquet`, where `area` is `traces` or `quarantine`. `trace_path(...)` builds it, and `parse_rel_path(...)` validates one (each component matches `[A-Za-z0-9][A-Za-z0-9._-]{0,63}`, with no `..`, absolute paths or extra levels). Example mode tags: `m0`, `m1-<cfg>`, `m2-<cfg>`. Paths contain no site names.
- **Index:** `data/index.jsonl`, append-only and written only by the collector. It holds labels and operator metadata (schema in `DATASET.md` §7). Labels come from the collector's ground truth, never from the traffic. The observer never reads the index.

## 9. Segmentation (P2 — final, ADR-004)
- One **streaming** `Segmenter` state machine (`cipherpeek.observer.segmenter`), configured in `configs/observer.yaml` → `segmenter`:
  - a segment **starts** at the first packet ever, or at the first packet after ≥ `idle_gap_s` of silence;
  - an open segment's **deadline** is `min(last packet + idle_gap_s, start + max_trace_s)`. A packet or a `tick(now)` at or past the deadline closes it; the reason is whichever deadline came first (`gap`, or `max_duration`, which is a cap hit). Packets at or after the deadline are not part of it;
  - it also closes as soon as it holds `max_packets` packets (`max_packets`, a cap hit);
  - after a cap hit, packets are ignored until one arrives ≥ `idle_gap_s` after the previous one, which starts the next segment (so the rest of a capped load never becomes its own trace);
  - segments with fewer than `min_packets` packets are discarded as noise (`kept=false`);
  - packet times are clamped to be non-decreasing, so capture reorders can't produce negative gaps.
- Values in use, and the evidence for them: ADR-004 (`results/phase2/segmentation_probe.json`).
- **Versioning:** `segmenter_version(cfg)` = `SEGMENTER_VERSION` (the algorithm) + `-` + the first 8 hex digits of the SHA-256 of the canonical parameter JSON. Traces, recordings and models record this tag, so changing a parameter changes it (CLAUDE.md rule 3).
- `segment_batch(events, cfg, end_t)` and `run_segmenter(...)` just run the streaming machine over a list, which guarantees batch == live. A hypothesis property test (`tests/unit/test_segmenter.py`) feeds the live machine arbitrary ticks, including ticks exactly at both deadlines, and checks that it emits exactly what batch does. Both code paths use the same comparison form (`t >= reference + limit`), so float rounding can't make them disagree.
- **Live ticks:** every `tick_interval_s`, the service calls `tick(now − tick_lag_s)`, so a load closes on silence without waiting for the next packet. The lag keeps ticks behind packets still in the capture pipe, which is what keeps live cuts identical to batch cuts. ADR-004 has the measured margin.
- **Training traces are cut by the live segmenter itself.** The collector *arms* the observer's recording API, and the observer writes the next complete segment to disk (§10).
- **Early prediction:** `features.truncate(trace, n)` (first `n` packets) is used both for training the early-prefix model and for live early predictions. `n` is `early_n` in `configs/models.yaml` (50 = `min_packets`, so every kept segment reaches it) and is recorded in the early model's meta, which is where live use reads it (P4, §13).

## 10. Observer service & live inference (P2 + P5 — final, ADR-014)
Pipeline: `Source (live capture | replay) → Segmenter → recorder + inference (early, final) → WS`.

**Sources.** `live` is the capture (§7). `replay` (`cipherpeek.observer.replay`) plays a **label-free playlist**: a JSON file `{"playlist_version": 1, "items": ["traces/<env>/<tag>/<round>/<id>.parquet", …]}` (OK traces only, validated by `parse_rel_path`). The observer never reads the index, so operator-side tools choose traces and write playlists (`cipherpeek demo playlist`, §11). Exactly one source feeds the pipeline:
- The live capture keeps running while replay is active. Its packets are counted (`live_ignored`), not segmented, so `/health` and `/idle` keep describing the real tunnel.
- A switch finishes the open segment (`end_reason: eof`) and starts a fresh segmenter whose ids continue.
- Recording is refused (409) while replaying, and a switch is refused (409) while a recording is armed, so a replay can never become a new trace.
- **Replay clock.** Virtual times start at 0.0. Each later trace starts `replay.gap_s` (> `idle_gap_s`) after the previous trace's last packet, so every trace is cut as exactly one segment, as when it was recorded. Playback is paced at `speed` (1 = real time). The tick loop uses the replay's `now()`, which is capped at the next packet still to be emitted, so a tick can't cut a trace early (the invariant the live ticker keeps with its lag). Replayed predictions equal offline predictions on the same files (unit test).

**Inference** (`cipherpeek.observer.inference`):
- At start-up every `configs/live.yaml` pair (final + early) is loaded through `registry.load` with the running FEATURE_VERSION and segmenter version. An entry that fails to load is reported in `/models` with its error and never used; the observer still captures and records. The service refuses a model bank that was checked against a different segmenter.
- The pair active when a segment **starts** is bound to it, so a hot swap (`POST /model`) applies from the next segment.
- **Early:** once the open segment holds the early model's `truncate_n` packets (from its meta, 50), that prefix is predicted. **Final:** when a kept segment closes, the whole segment is predicted. Discarded (short) segments get no prediction.
- A prediction takes the training path exactly: `to_trace` → (`truncate`) → `tabular.extract` → `predict_proba` → `models.metrics.ow_decision`. **Unknown** if the argmax is `unmonitored` or the best monitored probability < τ (τ from the meta, EXPERIMENTS §3.2). The top-3 lists monitored sites only.
- Predictions run inline in the event loop (RF ≈ 10 ms offline, `results/perf/inference_latency.json`). The capture queue absorbs packets meanwhile, and a model error is logged and counted, never fatal.
- **Latency.** `latency_ms` runs from the trigger (the n-th packet processed, or the cutoff) to the prediction being handed to the broadcaster (`time.perf_counter`). `cutoff_lag_ms` (final only) is how long after the silence deadline (last packet + `idle_gap_s`, or the duration cap) the cut was made. The cut is made by a tick `tick_lag_s` behind the clock, or by the next packet, so this lag is by design (ADR-004) and separate from NFR-1's target (`results/perf/live_latency.json`). What a user waits for after the page's last packet is `idle_gap_s` + cutoff lag + inference latency.
- The default pair is `inference.default_model` in `configs/observer.yaml` (m0 / baseline / rf, ADR-014).

| Endpoint | Purpose |
|---|---|
| `GET /health` | 200 while capturing (live observer) or running (host-only replay), else 503 (the compose healthcheck); includes `source` |
| `GET /status` | capturing, iface, `source`, `now`, idle seconds, capture counters (packets/bytes per direction, zero-payload, foreign, unparsed, queue drops), `live_ignored`, pipeline lag, segmenter state + parameters + version, active recording, WS clients/drops, `replay` progress, active `model`, loaded `models` (ids), `predictions` counts, `runtime` (system, machine, python, CPU count; no host name) |
| `GET /idle` | seconds since the last payload-carrying tunnel packet the observer has **parsed** (or since the capture started; `null` without a live capture). Packets still in the capture pipe aren't counted yet, so callers confirm silence with a second reading one drain margin later (`tests/integration/stackutil.py: wait_observer_idle`) |
| `POST /record/arm {trace_id, rel_path, timeout_s}` | write the next **kept** segment that **starts after arming** to `data/<rel_path>`. `rel_path` must be a valid trace path ending in `<trace_id>.parquet`. One recording at a time, trace ids are single-use, existing files are never overwritten (409); 409 while replaying. Discarded segments are skipped; no start within `timeout_s` → `timeout`. No labels are involved |
| `GET /record/{trace_id}` | state (`armed`/`recording`/`writing`/`done`/`timeout`/`error`) + `n_packets`, `bytes_out/in`, `duration_s`, `cap_hit`, `end_reason`, `started_at` (observer clock), `segmenter_version`, `skipped_short` |
| `GET /models` | `{active, swaps, models: [{mode_tag, attacker, algo, loaded, active, final: {model_id, threshold, truncate_n, n_classes}, early: {…}, error}]}` |
| `POST /model {mode_tag, attacker, algo?}` | hot-swap the active pair (`algo` defaults to the current one); applies from the next segment. 404 for a pair that isn't loaded, 409 when no models are loaded |
| `GET /source` · `POST /source {kind: live}` · `POST /source {kind: replay, playlist \| items, speed?, loop?, gap_s?}` | the active source; switch it. `playlist` is a plain file name in `replay.playlist_dir` (`data/playlists/`); `items` lists trace paths inline. 422 for an invalid request (unsafe name or path, speed above `replay.max_speed`, `gap_s` ≤ `idle_gap_s`), 404 for a missing playlist or trace file, 409 for a conflict (recording armed; `live` without a capture) |
| `WS /ws/events` | see below |

**WebSocket messages** (every one carries `type` and `source`: `live` \| `replay`):
- `hello {segmenter_version, model}`.
- `packets {events: [[t, direction, length], …]}`, batched every `ws_batch_interval_s` (or at `ws_batch_max_events`). In replay, `t` is the virtual time.
- `segment_start {seg_id, t}` and `segment_end {seg_id, kept, start_t, n_packets, bytes_out, bytes_in, duration_s, cap_hit, end_reason, segmenter_version}`.
- `prediction {seg_id, stage: early|final, n_packets, top3: [{label, p}], unknown, p_unmonitored, threshold, model_id, mode_tag, attacker, algo, latency_ms, cutoff_lag_ms (final)}`.
- `model {mode_tag, attacker, algo, final, early}` after a swap; `source {kind, live_available, replay}` after a switch; `replay_item {item, n_items, loop, trace_id, t}` just before each replayed trace's first packet, after the previous trace's segment was cut (the service cuts at `t` first: the same cut the packet would make), so the stream reads end → item → start at any speed. The opaque id lets operator-side tools join their own labels.
- Segment and control messages flush pending packets first, so the order is exact. A client that falls behind loses messages (`ws.dropped`), never the pipeline.

- `cipherpeek observer tail [--packets] [--count N]` prints this stream, including predictions (debug, and the P5 acceptance check).
- **Host-only replay** (fallback ladder rung C, `DEMO_RUNBOOK.md`): `uv run cipherpeek observer serve --source replay [--playlist data/playlists/<name>.json] [--speed S] [--loop]` runs with no capture at all (Docker can be stopped) and binds `127.0.0.1` by default. `POST /source` can start or change the replay later.

## 11. Collector & browser launcher (P3 — final, ADR-011, ADR-012)
Host-side package `cipherpeek.collector` (CLI `cipherpeek collect …` / `cipherpeek data …`). It talks to the stack only over the client (:7001), observer (:7002) and (P7) exit stats (:7003) HTTP APIs, and to sites only through the SOCKS5 proxy (:1080).

| Module | Role |
|---|---|
| `config` | `configs/collector.yaml` (endpoints, browser, visit, quality, rounds, probe, leak check) and `configs/sites.yaml` schemas; `collector_version()` |
| `browser` | the **single** Chromium launcher, shared by the collector and the judge demo: fresh profile + prefs + Local State, SOCKS5 with remote DNS, ONE merged `--disable-features`, headed UA in both modes, preflight on `chrome://version` / `chrome://prefs-internals` (`DATASET.md` §3) |
| `apis` | observer/client HTTP clients: health, confirmed idle wait, arm/poll recording, counter snapshots; `InfraError` for stack problems |
| `visit` | one attempt: idle → arm → launch → navigate → load → page metadata → adaptive dwell → close → recording result (`DATASET.md` §2) |
| `quality` | pure rules → `ok` or `quarantined` + reason (`DATASET.md` §5) |
| `index` | append-only `data/index.jsonl`, strict `IndexRecord` (`DATASET.md` §7) |
| `plan` / `run` | seeded per-round slot plan, resume from the index, scheduler (site gap, spread-out retries, attempt budgets, blocked sites, infra waits), progress log with ETA |
| `probe` | `collect probe`: candidate sites × N visits → `results/phase3/site_probe.json` |
| `leakcheck` | `collect leakcheck`: net-log idle browser + visits → `results/phase3/leakcheck.json` |
| `report` / `pack` | `data report` → `results/dataset/report_<tag>.json` + PNGs; `data pack` / `data unpack` (`.tar.zst` + sha256, `DATASET.md` §9) |
| `demo` (P5) | `demo visit <site_id\|https://…>`: the same launcher, **headed**, fresh profile; waits for a quiet tunnel, closes once the observer's segmenter has cut a kept segment (dwell bounds as in collection). It arms no recording and gives the observer no label. `demo playlist`: index selection → label-free replay playlist (§10); the play order (answer key) is printed to the terminal only |

- **Clock:** observer timestamps (`started_at`) are converted to the host clock with an offset measured at session start (lowest-RTT `/status` sample).
- **Segmenter parameters** (`idle_gap_s`, version) are read from the observer's `/status`, never copied. The confirm-idle margin `idle_confirm_s` equals the observer's `tick_lag_s` (unit test).
- **Parity runs (P5, ADR-011/014):** `collect run --kind parity --headed` labels lines `kind: parity` under their own tag (`parity-m0`), and every index line now records the browser mode (`headless`; older lines are `null` = headless). `scripts/collect_parity.sh` alternates headed and headless rounds in one session; `cipherpeek eval parity` scores the live models on them.
- **Defended modes (P7, ADR-016):** the mode tag names the mode and parameter set (`m1-<config_id>`; `pilot-m1-<id>` keeps a pilot apart). `collect run` switches the tunnel into it live, refuses a tag whose id differs from the running tunnel's or from this checkout's `configs/tunnel.yaml`, writes `data/defense_configs/<id>.json`, and re-applies the mode if a visit finds the tunnel out of it (`ModeMismatch`, e.g. after a restart). Each index line records `defense_config_id`, the visit's `shaping_delay_ms` (client up + exit down) and pad/dummy counter deltas.
- **Import rules:** the collector is operator-side. The observer path never imports it (`tests/threat_model/test_import_boundaries.py`), and it never hands the observer a label: only a random trace id and a label-free path.

## 12. Features & models (P4 — final, ADR-013)
- **Tabular features** (`cipherpeek.features.tabular`): `extract(trace) → float64[84]` in `FEATURE_NAMES` order (`<group>.<name>`), plus `truncate(trace, n)` and `extract_many`. It is a pure function of the 3-column trace array: anything else raises `TraceSchemaError` (`tests/threat_model/test_feature_inputs.py`). Eight groups, in the k-FP / CUMUL spirit:

  | group | n | describes |
  |---|---|---|
  | counts | 4 | packets per direction, outgoing share |
  | bytes | 10 | bytes per direction, outgoing share, size mean / std / median per direction |
  | sizes | 12 | size histogram per direction (bins [0,100), [100,300), …, [1400,∞)), as fractions |
  | bursts | 10 | runs of same-direction packets: number, packets and bytes per burst, big incoming bursts |
  | timing | 13 | duration, inter-arrival stats, time to 25/50/75 % of packets and 50 % of incoming bytes, packets/s |
  | cumul | 20 | cumulative signed bytes sampled at 20 evenly spaced points of the packet sequence |
  | early | 8 | signed sizes of the first 5 packets, direction/bytes of the first 20 |
  | ordering | 7 | position of outgoing packets, outgoing concentration per 20-packet chunk, the last 20 packets |

  Only `timing` reads `t`, so switching it off (`groups=` / `columns()`) removes all dependence on network timing (Exp 1 ablation; a property test checks that scaling time changes only `timing`).
- **Versioning:** the constants that define the set (bins, window sizes, number of CUMUL points, …) are named in code. `FEATURE_VERSION = f"{FEATURE_ALGO}-{8 hex of sha256(constants + names)}"`, so changing a constant changes the version by itself. Changing the logic must bump `FEATURE_ALGO`; a golden vector (`tests/unit/data/features_golden.json`, regenerate with `uv run python tests/unit/test_features_tabular.py --regen`) fails on any change in output. The registry refuses models with another version, and the feature cache is keyed by it.
- **Sequence** (`cipherpeek.features.sequence`, for S1): `to_sequence(trace) → float32[2, 5000]` (direction, direction × length / 1500, zero-padded), `SEQUENCE_VERSION`.
- **Dataset** (`cipherpeek.models.dataset`): `Selector(env, mode_tag, kinds)` → the OK index lines in a fixed order, traces read through `tracestore`, features (optionally of `truncate(trace, early_n)`), labels (`site_id`, or `unmonitored` in open world), groups = `round_id`, `data_hash` (the same hash as the P3 report) and the segmenter version (a selection mixing versions is refused). Features are cached in `artifacts/features/<FEATURE_VERSION>/<data_hash>[-n<k>].parquet` (trace ids + features, no labels).
- **Index read side** (`cipherpeek.common.index`): `IndexRecord`, `read`, `select`, `trace_file`, `data_hash`. The collector owns the write side. `capture`, `features` and `observer` may not import it (static + transitive threat-model tests).
- **CV** (`cipherpeek.models.cv`): `loro_folds` and `open_world_folds` (EXPERIMENTS §2.2–§2.3), both with an optional `subset` for inner folds; every fold is checked on construction (`FoldError`).
- **Algorithms** (`models.algos`, `configs/models.yaml`): scikit-learn `RandomForestClassifier` and `XGBClassifier` (hist), single-threaded, `random_state = seeds.model`.
- **Search + nested CV** (`models.search`): seeded random search (`search.n_iter` configs), closed world scored by mean inner top-1, open world by pooled inner AUPRC; `nested_cv` = search on the inner folds of each outer fold, refit, predict the outer test fold. All fits of a call run in one joblib batch.
- **Metrics** (`models.metrics`): EXPERIMENTS §3.1–§3.2 exactly (unknown rule, PR sweep, AUPRC, FPR @ TPR, best-F1 τ).
- **Training** (`models.train`, `cipherpeek train --env E --mode-tag M [--algo …]`): per algorithm, a `final` model (whole traces) and an `early` model (`truncate(trace, early_n)`, `early_n` in `configs/models.yaml`). Both are **open-world** (sites + `unmonitored`): search on the open-world folds of all rounds, τ = best F1 on those validation folds, then refit on everything and register.
- DF-style 1D-CNN (PyTorch, MPS): stretch S1.

## 13. Model registry & live mapping (P4 — final; P5 uses it)
- `artifacts/models/<model_id>/model.joblib` + `meta.json`, written atomically. `model_id = <mode_tag>-<attacker>-<algo>-<stage>-<8 hex of the training inputs>` (data hash, versions, truncate n, best params, seeds, selector), so retraining the same data reproduces the same id.
- `meta.json`: `model_id`, `created_at`, `git_sha`, `algo`, `stage` (final | early), `truncate_n`, `attacker` (`baseline` = trained on m0 | `aware` = trained on the defended mode), `train_mode_tag`, `data_selector`, `data_hash`, `n_traces`, `versions` (feature, segmenter, cipherpeek, sklearn, xgboost, numpy), `feature_names`, `classes`, `unmonitored_class`, `open_world` (`threshold`, `rule`, `validation_at_threshold`, `folds`), `params`, `search` (metric, configs scored, best), `seeds`, `cv_metrics` (paths of the Exp 4 / Exp 1 results).
- `registry.load(model_id, segmenter_version)` refuses a model whose `FEATURE_VERSION` or segmenter version differs from the running ones, or whose class count doesn't match its meta.
- **`configs/live.yaml`** (written by `cipherpeek train`) maps `(mode_tag, attacker, algo)` → `final` + `early` model ids; `threshold_source: model_meta`. The threshold **and the early model's n** are read from each model's meta, so live use can never disagree with training. `cipherpeek models check` loads every entry with the live version checks (segmenter version from `configs/observer.yaml`); `cipherpeek models list` lists the registry.
- **Live default (P5, ADR-014):** `configs/observer.yaml` → `inference.default_model` = m0 / baseline / **rf**; XGB is one `POST /model` away.

## 14. Console & dashboard (P6 — final, ADR-015)
**Console backend** (`cipherpeek.console`, host process, `cipherpeek console serve`, `127.0.0.1:8080`, `configs/console.yaml`). It reaches the stack only over the host-local APIs and serves the built UI from `dashboard/web/dist`.

| Module | Role |
|---|---|
| `links` | the observer WebSocket (reconnects with backoff), the ~2 Hz poll of client `/status`, exit `/stats`, observer `/status` + `/models`, the ~20 Hz packet flush, and `Control` (mode → client `PUT /mode`; attacker/algo → observer `POST /model`; source → observer `POST /source`) |
| `hub` | the one aggregated state, fanned out to every UI client (bounded queue each; a slow UI loses messages, never the console). Observer messages are forwarded in order: pending packets are flushed before any other message. Every component can be down: its part is `null` + an error, and the UI shows "disconnected" |
| `stream` | pure logic: packet batching + display thinning (evenly spaced, the count is reported), the 30 s packet history for a UI that (re)connects, the ground-truth binder, `bo_live` / `to_live`, attacker → model tag |
| `visits` | judge visits on **one worker thread** that owns the Playwright session (the shared launcher, headed, `collector.run.open_session` + `collector.demo.demo_visit`, ADR-011/012); one visit at a time; tunnel counters read at launch and after close; a broken session is rebuilt for the next visit |
| `labels` | replay ground truth: `replay_item.trace_id` joined with `data/index.jsonl` (operator side, never in the observer). P11: index kinds that name a collection (`overhead`, `parity`) are reported as the site's own kind from `sites.yaml` |
| `acts` | P11: schema of `configs/demo.yaml` (act presets + their replay playlists) |
| `results` | results-view cards: values read from `results/` at request time by JSON pointer (`configs/console.yaml` → `results.cards`), each with its source `<file>#<pointer>` and the file's provenance label |

| Endpoint | Purpose |
|---|---|
| `GET /api/state` | UI settings (`ui` in console.yaml), the picker's sites, attackers, the current status |
| `GET /api/sites` | `{id, kind, group}` per configured site, monitored first, `sites.yaml` order. **Never URLs or hosts** |
| `POST /api/visit {site_id}` | 202 and the visit starts on the worker; 404 unknown site, 503 observer unreachable, 409 replaying or a visit already running |
| `POST /api/mode {mode}` | forwarded to the client; its 409 for an unsupported mode is passed through |
| `POST /api/attacker {attacker: baseline\|aware, algo?}` | → observer `POST /model {mode_tag, attacker, algo}`, mode tag = `m0` for the baseline attacker, `m<current mode>` for the defense-aware one (THREAT_MODEL §7) |
| `POST /api/source {kind: live}` · `{kind: replay, playlist, speed?, loop?}` | forwarded to the observer (playlist = a plain name in `data/playlists/`) |
| `POST /api/act {act_id, speed?}` (P11) | an act preset from `configs/demo.yaml`. Live: client `PUT /mode` (if the mode differs), then the act's attacker on the client's own mode tag. Replay: the act's model first (`m0` or the act's `mode_tag`; no tunnel client needed), then the act's playlist. 409 while a visit runs |
| `POST /api/reset` (P11) | back to the Act 1 start: live source (when the observer has a capture), mode 0, baseline; clears the hub's history, recent segments and last visit and broadcasts `{type: reset}`. 409 while a visit runs |
| `GET /api/playlists` · `GET /api/results` | playlist names · result cards |
| `WS /ws` | `snapshot` on connect (30 s packet history, recent segments/predictions/truths, status), then: `packets {source, events, thinned}` (≤ 20 Hz), the observer's `segment_start/end`, `prediction`, `model`, `source`, `replay_item`, `hello` (unchanged), `truth {seg_id, label, kind, via: visit\|replay}`, `visit {stage, …}`, `observer_link`, `status` (~2 Hz: health, client/exit/observer summaries, models, gauges, visit) |
| `GET /results/<path>` · `GET /` | figures/JSON from `results/` · the built UI |

- **Ground truth (operator side).** A judge visit announces its site when the browser launches; a replay announces its trace id. The next `segment_start` is bound to it (a `truth` message). If that segment is discarded (too short), the truth waits for the next one, but only while its visit or replay item is active, so it never lands on unrelated traffic. Truth goes to the UI only; `tests/threat_model/test_console_label_free.py` checks that no label, URL or host reaches the observer's API.
- **Gauges (EXPERIMENTS §3.4).** BO = `(Δwire − Δraw) / Δraw` over both directions of the client's tunnel counters between the visit's launch and close (live while it runs). TO = this visit's Navigation Timing load vs the site's median m0 load in `results/baselines/page_load_m0.json` (`cipherpeek eval baselines`). Both are "—" until a visit has been measured. The visit records its tunnel mode; in Mode 0 the TO caption says it is only site/network variation.
- **Waveform clock.** Live packet times are the observer's epoch; replayed times are virtual. The UI extrapolates the observer's clock from the 2 Hz status (`clock`, `clock_rate` = 1 live, the replay speed in replay), never steps back, and clears the waveform on a source switch.
- **Mode buttons** come from the client's `/status` → `supported_modes`, the attacker and model buttons from the loaded `/models` pairs; anything unavailable is disabled with the reason as its tooltip. **Defense-aware** = the model trained on the client's exact `mode_tag` (`m1-<config_id>`); a mode switch moves an active aware attacker to the new mode's model, or to the baseline (P7, ADR-016). While the exit hasn't acknowledged a switch, the mode label says "exit syncing…".

**UI** (`dashboard/web`, React 19 + Vite + TypeScript, `make web` → `dist/`, `make web-dev` = Vite on :5173 proxying the console). Fonts are bundled from `@fontsource` (B612, B612 Mono, Barlow Condensed); nothing loads from a CDN. Direction **A · Seismograph** (chosen by the user in P6): navy ink, amber = outgoing (above the line), azure = incoming (below), a colour-blind-safe pair always paired with ▲/▼; magenta only for REPLAY.
- **Live view:** health bar (console link, tunnel client, exit, observer, capture, models, browser, each with a word) · control strip (mode, attacker, model, source) · the waveform (canvas, rolling 30 s, per-2-px column the largest packet per direction, page loads shaded, the early/final guess **pinned onto its load** with ✓/✗ against ground truth) · "What the observer sees" (the last rows of t/direction/length from the packet stream, the forbidden fields struck out and redacted) · the observer's guess (top-3 bars with τ, EARLY provisional / FINAL, UNKNOWN with its reason, ground truth, recent loads; a short segment doesn't replace the last verdict; from P7 every segment of the demo browser after its page load (a site's late requests and the close burst, which can pass the 50-packet floor in Mode 1) is tagged by the console (`kind: after`: while the visit runs and up to `stream.close_burst_window_s` after the browser closed; since the P11 dry run also anything between the browser's launch and its navigation, the stage at which the site's truth is bound; ADR-019 amendment). It never takes the verdict panel, stays out of "Recent page loads", and its pin is labelled "after load" (ADR-016) · site picker (12 monitored sites + a menu of background sites) · BO/TO gauges · the REPLAY banner (full width, magenta frame on the waveform).
- **Act row (P11, task 11.5):** above the controls, one button per act (`Act 1` … `Act 3b`, title underneath) and **Reset for the next judge**. The button whose mode + attacker match the current state is highlighted (in replay: the attacker + model tag; the act clicked last wins a tie). Disabled while a visit runs. Site buttons are larger (a judge clicks them). Screenshot: `docs/screenshots/p11-kiosk-1920.png`; replay rung C with the act row: `p11-rungC-act3b-1920.png`.
- **Results view:** one card per configured result file (values with `± std` / `x of n`, figures with a lightbox, source path, created_at, git sha).
- **Layout:** root size `clamp(13px, min(0.95vw, 1.7vh), 22px)` (18 px at 1920×1080, 13 px at 1366×768); grid rows controls / waveform (the rest) / lower row. Screenshots of every state: `docs/screenshots/p6-*.png` (`scripts/dashboard_screens.py`).

## 15. Evaluation harness & results layout (P4 → P10)
- `cipherpeek eval <exp>` (P4: `exp1`, `exp4`, `latency`) and `make eval` (everything, P10). Experiment definitions and data selectors are in `configs/experiments.yaml`; search spaces and seeds in `configs/models.yaml`. Features are cached by `(FEATURE_VERSION, data hash)`.
- `cipherpeek.eval`: `harness` (provenance block, mean ± std, per-variant datasets), `exp1`, `exp4`, `latency`, `plots` (static PNGs: dataviz reference palette, light surface, LIVE / SIMULATED / REPLAY corner badge).
- `results/<exp>/metrics.json` + figures `*.png`. Every JSON carries `provenance` = `{experiment, label: LIVE|SIMULATED|REPLAY, created_at, git_sha, data_selector, data_hash, n_traces, versions, seeds}`. Re-running an experiment on the same data reproduces its JSON except `created_at` / `git_sha` (P4: checked for Exp 1 and Exp 4, and by unit tests).
- `results/perf/inference_latency.json`: per-model extraction + predict time per trace (warm, single-threaded), with machine info (no host name).
- `results/baselines/page_load_m0.json` (P6, `cipherpeek eval baselines`): median m0 page-load time per site, the live TO gauge's reference.
- `results/phase6/act1_rehearsal.json` (P6, `scripts/dashboard_screens.py --act1`): the Act 1 rehearsal from the dashboard (small n, rehearsal evidence).
- **As built (P10, ADR-018):**
  - `configs/results.yaml` is the results registry: one group per command that writes into `results/` (kind, command, `make_eval`, `compare` policy, file globs, label overrides, files written elsewhere). Every JSON/PNG under `results/` belongs to exactly one group (unit test).
  - `make eval` = `cipherpeek eval all` (`cipherpeek.eval.all`): trains any `configs/live.yaml` model missing from `artifacts/models/` (a fresh clone), runs the `make_eval` groups in order in-process through the CLI, writes each step's runtime to `results/repro/eval_runtime.json`, then `eval index` and `report`. ~4.5 min with the SIMULATED sweep cached; the clean room's fresh run is in `results/repro/clean_room.json`.
  - `results/index.json` (`cipherpeek eval index`, `cipherpeek.eval.registry`): every file with its label, the primary JSON's provenance, the command that writes it and whether `make eval` does. The console serves it at `GET /api/results/index` and the dashboard's results view shows every figure from it under the result cards.
  - `docs/RESULTS.md` is **generated** (`cipherpeek report`, `cipherpeek.eval.report` + `templates/RESULTS.md.j2`): numbers only through formatting filters on JSON values, no timestamps; tests check each number against the results JSON, the committed file against a fresh render, and the template text for digits.
  - Clean room (`cipherpeek eval clean-room`, `cipherpeek.eval.repro`): clone the committed HEAD, restore the releases in `configs/results.yaml` → `clean_room.releases`, `make setup eval` from scratch, compare canonical JSON hashes (`created_at` / `git_sha` dropped) → `results/repro/clean_room.json`.
  - `git_sha()` ignores changes to generated outputs (`results/`, `docs/RESULTS.md`), so results written by later `make eval` steps keep a clean sha.

## 16. Configuration files
| File | Contents | Created |
|---|---|---|
| `configs/tunnel.yaml` | ports, IPs, frame sizes; P7: `shaping` (ack timeout, `mode1` buckets / PAD rate / active window, hashed into the config id) | P1 (P7, P9) |
| `configs/observer.yaml` | capture (subnet, endpoints, port, snaplen, buffers), segmenter params, service (port, data dir, ticks, WS batching, recording limits), inference (default model pair), replay (gap, speed, max speed, playlist dir) | P2 (P5) |
| `configs/sites.yaml` | monitored + unmonitored sites (id, url, kind, notes) | P3 |
| `configs/collector.yaml` | browser flags/prefs, timeouts, dwell, quality thresholds, rounds, seeds | P3 |
| `configs/models.yaml` | `early_n`, seeds, search budget + metrics, algorithms + search spaces (the feature set itself is versioned code) | P4 |
| `configs/live.yaml` | `(mode_tag, attacker, algo)` → final + early model ids, written by `cipherpeek train`; thresholds and early n come from model meta | P4 (P5 reads it) |
| `configs/experiments.yaml` | experiment definitions: data selectors, algorithms, variants, figure options; P5: `parity` (selector, models, pre-registered flag rule) and `live_e2e` (model, visits, NFR-1 target); P6: `baselines.page_load` (the TO reference selector); P7: `exp2` (m0 + Mode 1 selectors, algos), `size_hist`; P8: `sim_validity`, `exp3_sim` (grid K × P × delay × coverage, ablations, the demo delay limit) | P4 (P5, P6, P7, P8) |
| `configs/console.yaml` | console bind + dist + playlist dir, stack endpoints, UI stream rates/limits (P7: `close_burst_window_s`), UI settings, the TO baseline path, results-view cards (file + JSON pointers) | P6 (P7) |
| `configs/mode2.yaml` | Mode 2 design parameters (cell, slot, coverage, trie prefix, tail, routing, seed, set costing; ADR-007) | P8 |
| `configs/mode2_points.yaml` | chosen Mode 2 operating points, written by `cipherpeek eval exp3-sim` (rule in EXPERIMENTS §4) | P8 |
| `configs/preflight.yaml` | P11: what `make preflight` checks per profile (compose services, egress URL, MTU + offloads, disk minimum, act playlists, the test-load site/modes/attackers and timeouts, the reset state) | P11 |
| `configs/demo.yaml` | P11: the act presets (mode, mode tag, attacker, playlist) and the replay playlists' selectors (the interleaved overhead session) | P11 |
| `configs/calibration.yaml` | P11: venue calibration sizes (modes, rounds, visits, background visits) and the evaluation's algorithm + the timing-free variant's dropped groups | P11 |
| `configs/results.yaml` | the results registry: which command writes which `results/` files, what `make eval` runs and in which order, clean-room compare policies and the releases the clean room restores | P10 |

## 17. Repository layout
```
cipherpeek/
├── CLAUDE.md  PROGRESS.md  README.md  cipherpeek-project-brief.md
├── Makefile  pyproject.toml  uv.lock  .python-version  .gitignore  .gitattributes
├── .github/workflows/ci.yml          # lint + unit tests on push (P0)
├── configs/                          # YAML configs (§16)
├── deploy/
│   ├── compose.yaml                  # client, exit, observer, origin(test)
│   ├── docker/base.Dockerfile
│   └── spike/                        # Phase 0 MTU/offload spike
├── scripts/                          # doctor.sh, net/disable_offloads.sh, smoke_browser.py; P11: calibrate.sh, ladder_offline.sh, restore_data.sh
├── src/cipherpeek/
│   ├── cli.py                        # typer root: tunnel, observer, collect, data, train, eval, report, console, demo
│   ├── common/                       # config, schema (PacketEvent, TRACE_COLUMNS), tracestore, paths, logging
│   ├── tunnel/                       # framing, session, client (socks5, mux), exit, shaper, policies/ (mode0, mode1), control (CONTROL messages), control_api, certs
│   ├── capture/                      # tcpdump|tshark source, iface detection (ONLY code that sees IPs)
│   ├── observer/                     # segmenter, recorder, replay, inference, service, api, tail
│   ├── collector/                    # browser launcher, visit, quality, rounds, leakcheck, report/pack, demo
│   ├── features/                     # tabular, sequence, truncate
│   ├── models/                       # dataset, cv, train, registry
│   ├── morph/                        # P8 Mode 2 design: bursts/demand, radix trie, slot engine, sets, template books (operator-side)
│   ├── eval/                         # exp1..exp5, sizes (P7 histogram), latency, parity, live_e2e, baselines, simulate (P8), exp3_sim (P8), plots; P10: all (make eval), registry (index), repro (clean room), report + templates/ (RESULTS.md)
│   ├── console/                      # aggregator, api, demo-visit bridge; P11: acts (configs/demo.yaml)
│   ├── preflight/                    # P11: `make preflight` (checks, profiles live/replay/host)
│   └── calibration/                  # P11: venue calibration (held-out evaluation, apply)
├── dashboard/web/                    # React + Vite + TS (dist/ gitignored)
├── tests/{unit,threat_model,integration,live}/
├── docs/                             # P10: RESULTS.md (generated), POSTER_NOTES.md, references.bib
├── results/                          # committed JSON + PNG outputs
├── data/  artifacts/  certs/         # gitignored
```
Import rules (enforced by `tests/threat_model/test_import_boundaries.py`): `features`, `models` and `observer` never import `tunnel`, `collector`, `console` or `morph` (P8). `console` imports only `common` and `collector` and talks to the stack over HTTP/WS (`tests/threat_model/test_console_label_free.py`). Only `capture` touches tshark output, IP fields or capture tools, and its public API returns `PacketEvent` only.

### 17.1 Demo hardening (P11, ADR-019)
- **Preflight** (`cipherpeek preflight`, `make preflight [PROFILE=live|replay|host] [SITE=…]`, `configs/preflight.yaml`): power, disk, Docker + compose health, tunnel (connected, synced, Modes 0–2 offered, every aware model's tag a default variant), capture (each end's tunnel iface: MTU, TSO/GSO/GRO off; the observer capturing the client's iface, no queue drops), egress through SOCKS, models (every `live.yaml` pair loaded with the same ids: a stale image fails here), results files, act playlists, the console (UI built, WebSocket snapshot, health bar), then per profile: **live** = one judge visit per mode through the console (mode + attacker switched like the act buttons, the visit's final verdict matched by its truth-bound segment) and a reset to the Act 1 start; **replay/host** = one replayed trace's final verdict (only segments that start after the observer's `source` message count). Each run's JSON goes to `logs/preflight/` (a health check, not a result).
- **Fallback ladder:** A/A′ `make up` + `make preflight`; B `make up-offline` (`compose up --no-build`: a cached build still asks the registry for the base image) + `make preflight PROFILE=replay`; C `make replay-host ACT=…` (host observer, `--source replay`) + `make console` + `make preflight PROFILE=host`. `scripts/ladder_offline.sh` runs B and C with Wi-Fi off and restores it.
- **Calibration** (`make calibrate ENV=<venue>` → `scripts/calibrate.sh`: `collect run` per demo mode with the venue env, then `cipherpeek calibrate fit`): `Selector(env="home-wifi+<venue>")` selects several envs, with rounds qualified by env (`<venue>/r01`) so each network round is its own CV group; a single env behaves as before. The venue's last round is held out and scored with the home model, a timing-free home model (`train_one(groups=…)`: a column-picking pipeline in front of the estimator, so it still takes the full feature vector; the groups enter the model id) and a home + venue model → `results/calibration/<venue>.json`. `cipherpeek calibrate apply --env <venue>` / `--no-timing` registers final + early models for every demo mode and rewrites `configs/live.yaml`; then `make up`.

## 18. Tech stack
Python 3.12 (uv-managed) · asyncio + `ssl` (TLS 1.3) · FastAPI + uvicorn + websockets · pydantic · numpy · pandas · pyarrow · scikit-learn · xgboost · joblib · matplotlib · playwright (Chromium) · typer · pyyaml · httpx · pytest + pytest-asyncio + hypothesis · ruff · Docker Desktop + Compose v2 · tcpdump + tshark · React + Vite + TypeScript (dashboard) · PyTorch (stretch S1). Exact versions are pinned in `uv.lock` and `package-lock.json`.

## 19. Testing strategy
| Layer | Marker | Needs | Examples |
|---|---|---|---|
| Unit | `unit` (default) | nothing | framing round-trip, segmenter, features, policies, trie |
| Threat model | `threat_model` | nothing (static) / Docker (integration subset) | schema = 3 columns, import boundaries, hostname never observed |
| Integration | `integration` | Docker stack + `origin` | byte-exact downloads through the tunnel, mode switch mid-download, capture filter |
| Live | `live` | internet | Chromium loads real sites, leak check, live end-to-end prediction |

`make test` runs unit + static threat-model tests (also in CI). `make test-int` and `make test-live` are run by Claude during the phases that need them.

## 20. Open items (decided in their phases)
- ~~Flow-control design (WINDOW frames vs. read-pausing) — P1.~~ Decided in P1: per-stream credit `WINDOW` frames (§5.1).
- ~~Whether asyncio's SSL transport keeps the 1 frame : 1 record mapping — P1.~~ Verified in P1: yes (§5, `tests/integration/test_frame_record.py`).
- ~~Final `idle_gap_s` and whether to keep pure ACKs — P2 (with data).~~ Decided in P2: ADR-004, ADR-005.
- ~~Headless vs headed Chromium parity between collection and demo — P3/P5 (ADR-011).~~ Checked in P5: not flagged (ADR-011 outcome, `results/phase5/parity_check.json`).
- Mode 2 algorithm details — P8 (ADR-007).
