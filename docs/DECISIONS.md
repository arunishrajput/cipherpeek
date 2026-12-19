# CipherPeek — Architecture Decision Records

> Format: **Status** (Proposed / Accepted / Superseded / Pending) · Context · Decision · Consequences · Evidence.
> Add new ADRs at the bottom. Never delete one; supersede it instead. Statuses below are as of the planning session (2026-12-12).

---

## ADR-001 — Tunnel transport: TLS 1.3 over a single TCP connection, custom framing
- **Status:** Accepted (P1, 2026-12-13): the frame→record mapping was verified on the real link.
- **Context:** Padding and dummy traffic only work inside our own tunnel (brief §5.1). We need typed frames (data / padding / dummy / control), live policy changes, and per-packet size control in shaped modes.
- **Decision:** Python asyncio + stdlib `ssl` (TLS 1.3 only), one connection client→exit, a custom 10-byte frame header (`ARCHITECTURE.md` §5), `TCP_NODELAY` on both ends, and a pinned self-signed exit certificate.
- **Alternatives:** WireGuard (kernel-level, no app framing for padding); QUIC/aioquic (exact packet control, but much more complexity); an SSH tunnel (no padding control); Tor pluggable transports (overkill, off-topic).
- **Consequences:** simple to build and test. Head-of-line blocking is inherent. TCP may coalesce or segment frames, so shaped modes keep frames ≤ 1426 B. **Risk:** asyncio's SSL transport could merge frames into one record, which P1 checks; the fallback is `ssl.SSLObject` + `MemoryBIO`.
- **P1 refinements:**
  - Flow control is per-stream credit (`WINDOW` frames), not read-pausing, so one stalled browser socket can't stall the shared connection (`ARCHITECTURE.md` §5.1).
  - The client trusts only the pinned cert and also checks its fingerprint; no SNI is sent; the exit sends no session tickets; the client container never receives the exit key.
- **Evidence (P1):**
  - `tests/integration/test_frame_record.py` (green on 2026-12-13) captures tunnelnet in the client container while a probe sends payloads of 1, 100, 517, 1000 and 1416 B through the tunnel to the origin echo.
    - In both directions, each frame (payload + 10 B header) appeared as exactly one TCP segment of frame + 22 B carrying exactly one TLS record of length frame + 17 (segments 33, 132, 549, 1032, 1448).
    - A 1417 B payload (a 1427 B frame) split into 1448 + 1, confirming the 1426 B budget is exact.
    - The `SSLObject`/`MemoryBIO` fallback was not needed: asyncio's SSL transport calls `SSL_write` once per `write()`.
  - Also green: unit tests `tests/unit/test_framing.py`, `test_session.py`, `test_tunnel_loopback.py`, `test_certs.py`; integration tests `test_tunnel_transfers.py` and `test_tunnel_resilience.py`.

## ADR-002 — Topology: single Mac, Docker Desktop containers for client/exit/observer
- **Status:** Accepted (user decision, 2026-12-12).
- **Context:** There's one demo laptop (macOS, Apple M4 Pro). Captured sizes must reflect a realistic MTU of about 1500 (brief §6.1), but on macOS the host↔container path goes through Docker Desktop's userspace proxy and `lo0`, which distorts sizes.
- **Decision:** The client, exit and observer run as Linux containers on a private internal bridge `tunnelnet` (MTU 1500, offloads off). The observer shares the client's network namespace. The browser, collector, console and ML tooling run on the host. All published ports are bound to `127.0.0.1`.
- **Alternatives:** a second laptop (more realistic link, but two machines and a dependency on the local network); a cloud VPS exit (real WAN link, but costs money and needs outside connectivity); a UTM Linux VM (the fallback if Docker fails the spike).
- **Consequences:** portable, a one-command stack, and works offline (except the exit's internet access). The client↔exit RTT is near zero; an optional `tc netem` delay can add WAN realism. If a remote exit is added later, it's a config change (exit IP/port) plus the same offload handling.
- **Evidence:** P0 spike PASS: `results/spike/mtu_offload.json` (realistic ≤ 1514-byte frames on an MTU-1500 Docker Desktop bridge once offloads are off; see ADR-003). The UTM fallback isn't needed.

## ADR-003 — Capture method: tcpdump | tshark in the observer container, tunnel 5-tuple only, offloads disabled
- **Status:** Accepted (P0 spike PASS for the offload approach, 2026-12-12; capture pipeline final in P2, 2026-12-13).
- **Context:** What we analyse must equal what an external observer on that link would see (brief §13). veth TSO/GSO/GRO can create >MTU "packets" in captures. Live segment cutoffs also need packets delivered promptly (ADR-004).
- **Decision (final, P2):**
  - `tcpdump -i <tunnelnet if> -s 96 -B <KiB> --immediate-mode -U -n -w - "tcp and host <exit> and port 8443" | tshark -r - -l -n -Q -T fields -e frame.time_epoch -e ip.src -e tcp.len` → `PacketEvent` (`cipherpeek.capture`, ARCHITECTURE §7). The pipe means no capture file is ever written, and the observer container's root filesystem is read-only.
  - `ethtool -K <if> tso off gso off gro off` on the tunnel interfaces of client **and** exit.
- **P2 amendment: tcpdump instead of dumpcap.** The plan (and P1's test helper) used `dumpcap -w - | tshark -r -`. dumpcap 4.0 has no immediate mode, so libpcap delivered packets in blocks: dumpcap's 250 ms read timeout showed up as up to 250 ms between capture and parse. That is as large as the segmenter's tick lag, so a live cutoff could close a segment before its last packet arrived. `tcpdump --immediate-mode -U` (already in the image) keeps the same interface, filter, snaplen, pipe and parser and hands every packet over at once. The integration reference capture (`tests/integration/stackutil.py`) still uses dumpcap, so observer and reference are different tools.
- **Alternatives:** Scapy (slower); a raw AF_PACKET socket (more code); socket stats from the tunnel itself (not what an external observer sees); tshark's own live capture (writes a temp pcapng in `/tmp`).
- **Consequences:** a simple, robust, battle-tested parser. The container needs NET_RAW/NET_ADMIN; tcpdump drops root to its own user after opening the interface.
- **Evidence:**
  - P0 spike `results/spike/mtu_offload.json` (generated by `scripts/spike_mtu.sh`): with default offloads the bridge capture shows max frame.len 65226 (sender side) / 65226 (receiver side); with `tso gso gro off` on **both** containers, max frame.len = 1514 and max tcp.len = 1448 in both directions, with 0 tshark drops across all runs.
  - P2 `results/phase2/capture_latency.json` (`scripts/capture_latency.py`, git `2c77375`): capture-to-parse lag per packet, same container clock.
    - Spaced small requests (each after a quiet second): dumpcap p50 0.149 s, max 0.2125 s; tcpdump p50 0.0004 s, max 0.0015 s.
    - 10 MB bulk download (parser backlog): dumpcap max 0.2551 s; tcpdump p99 0.0303 s, max 0.0312 s.
  - P2 tests (green 2026-12-13): `tests/integration/test_observer.py::test_max_length_is_one_mss_during_bulk_download` (max length = 1448 = one MSS); `tests/threat_model/test_capture_filter.py` (tcpdump on the tunnel iface only with the tunnel BPF; observer events equal an independent dumpcap capture packet for packet; SOCKS-hop and API traffic invisible).

## ADR-004 — Segmentation: one streaming idle-gap segmenter shared by training and live
- **Status:** Accepted (P2, 2026-12-13): parameters chosen from the segmentation probe.
- **Context:** Brief §5.5 / §6.4: the live cutoff must exactly match the training cutoff.
- **Decision:** A streaming state machine (`cipherpeek.observer.segmenter`, rules in ARCHITECTURE §9): a segment starts after an idle gap ≥ `idle_gap_s`; its deadline is min(last packet + `idle_gap_s`, start + `max_trace_s`); it also closes at `max_packets`; after a cap hit it waits for a real gap; segments below `min_packets` are discarded. Batch cutting runs the same machine (property-tested). Training traces are cut **by the observer itself** through the armed recording API. Live ticks run `tick_lag_s` behind the clock.
  - **Values:** `idle_gap_s` = 2.5, `max_trace_s` = 30, `max_packets` = 20000, `min_packets` = 50, `tick_lag_s` = 0.25 → `segmenter_version` `1-9fc426e9`. That is exactly the (2.5 s, 30 s) candidate in the probe's sweep.
- **Selection rule.** The worse failure is splitting a load before its load event: it truncates the core of the trace. A late burst merging into the tail only adds a few packets. So `idle_gap_s` gets the most margin over the largest gap seen before any load event that still keeps the browser-level post-load burst out. Among those, the earliest cutoff wins.
- **Consequences:**
  - Defenses must stay silent when idle (ARCHITECTURE §6.3), otherwise segmentation breaks. That is a stated limitation.
  - Changing a parameter changes `segmenter_version` and invalidates the models.
  - A final live prediction comes ≥ 2.5 s after a load's last packet; the early-prefix model (P5) covers the wait.
  - A site with irregular post-load activity can produce an extra kept segment after the main trace. Armed recording only ever records the first one, so training data is unaffected; P5 must decide whether to predict on such follow-ups.
- **Evidence:** `results/phase2/segmentation_probe.json` (`scripts/segmentation_probe.py`, run `20261213T060432Z`, analysis at git `f939a45`). 5 public landing pages × 3 rounds, fresh Chromium 160.0.8195.19 profile per visit with the DATASET §3 flags, 10 s dwell after `load`, ≥ 8 s verified silence around every visit; 15/15 visits loaded; 0 capture queue drops; pipeline lag max 0.0115 s.
  - Gaps before the load event: 16 830 gaps, p99 0.0295 s, max **1.676 s** (github; per-visit max p50 0.133 s). 2.5 s leaves ×1.49 margin (2.0 s would leave ×1.19).
  - After the load event, three sites (wikipedia, python, rust-lang) show a 7-packet burst 4.82–4.89 s after navigation, probably browser-side; the P3 leak check should identify it. The smallest gap from a main trace's end to that burst is 3.24 s (python r2, from `per_visit[].live_segments`), so it stays out at 2.5 s (×1.29); at ≥ 4.0 s the sweep merges it into traces. Github's own post-load activity followed its main trace after 2.30 s (r2) and 2.77 s (r3), so with 2.5 s it merges in r2 and stays separate in r3.
  - Sweep at 2.5 s / 30 s: 14 visits → exactly one kept trace; 1 visit (github r3) → one main trace plus a kept 59-packet post-load segment; 0 missing; 0 cap hits; 0 traces that include the browser close; the main trace holds p50 0.993 / min 0.954 of the visit's packets until close and ends p50 0.40 s / max 5.25 s after the load event.
  - Caps: the longest main trace was 3483 packets / 8.39 s (github r1, live run at 2.0 s), so 30 s and 20 000 leave ≥ ×3.5 and ×5.7 margins. No candidate ≤ 4.0 s hit a cap even at `max_trace_s` 15.
  - `min_packets`: the smallest main trace was 141 packets (wikipedia r1); close bursts were 2–24 packets and other fragments ≤ 24, except the 59-packet github follow-up.
  - Close and stragglers: browser close produced 2–24 packets (discarded); no packet arrived later than 1 s after the browser closed in any visit.
  - `tick_lag_s` 0.25: a packet that follows a quiet period (the only case that can race a gap cutoff) reaches the parser within 0.0015 s (`results/phase2/capture_latency.json`, tcpdump); even a parser backlog under a 10 MB burst stayed ≤ 0.0312 s.
- **Notes for P3:**
  - **Dwell.** Choose `dwell_s` > (main trace end after load, ≤ 5.25 s here) + `idle_gap_s`, so the browser close never joins the trace.
  - **Quality rule.** Consider adding `cut_before_load` (the recorded segment ended before the page's load event).
  - **Start before navigation.** The segment starts 0.01–0.06 s before the `goto` call, with 2–4 packets from the browser launch. The "segment started before navigation" rule must compare against the launch time or allow that tolerance.

## ADR-005 — Length semantics: TCP payload bytes; drop zero-payload segments; relative time
- **Status:** Accepted (P2, 2026-12-13, revisited with probe data; decision unchanged).
- **Context:** The observer sees full frames. Pure ACKs carry no size information beyond timing and add noise. IP/TCP header sizes are constant.
- **Decision:** `length = tcp.len`, drop segments with `tcp.len == 0` (counted per direction in `/status`), `direction` ±1 from the tunnel endpoints, `t` relative to the trace's first packet.
- **Why keep dropping them (P2):**
  - A zero-payload segment carries no length by definition.
  - Its count and timing are set by the receiving kernel's ACK policy in response to the data segments the observer already sees. Under a defense (P7, P9) the ACKs answer the *shaped* stream, so they can't reveal the real one either.
  - Keeping them would add events without adding size information, and would shift `max_packets` and every count feature.
- **Consequences:** features reflect tunnel data volume and shape. ACK-timing features are deliberately excluded. If later data suggests otherwise, supersede this ADR.
- **Evidence:** `results/phase2/segmentation_probe.json` → `zero_payload_segments`: over the 15 visits, 3645 zero-payload segments vs 18 304 payload-carrying ones (16.6 % of all segments). 2994 of them (82 %) were outgoing, i.e. mostly the client's ACKs for downloaded data. The capture filter test shows the remaining events match an independent capture exactly (`tests/threat_model/test_capture_filter.py`).

## ADR-006 — Dashboard stack: FastAPI console on the host + React/Vite/TS static UI
- **Status:** Accepted (planning).
- **Context:** It must look like a polished security product, update live, survive poor Wi-Fi (no CDN), and be built across several sessions by Claude.
- **Decision:** A host-side FastAPI console (aggregates the observer, client and exit; launches demo visits through the shared browser launcher), one WebSocket to the UI, and a React + Vite + TypeScript frontend built to static files served by the console. Canvas waveform; all assets bundled.
- **Alternatives:** no-build vanilla JS + Chart.js (fewer tools, but harder to keep coherent across many sessions); Streamlit (not real-time enough, generic look).
- **Consequences:** needs Node at build time only. `make web` builds `dist/`, and preflight checks that it exists.

## ADR-007 — Mode 2 algorithm (Chameleon-inspired many-to-many morphing)
- **Status:** **Accepted** (P8, 2026-12-14). Routing by destination and the primary operating point are user decisions (2026-12-14). Every number below is **SIMULATED** unless marked LIVE.
- **Context:**
  - Papers read for this decision (`RESEARCH.md`):
    - **Chameleon** (Cui et al., arXiv:2608.20160): picks morphing candidates with high intra-class diversity and low inter-class disparity (HiLoD), maps each trace at random to one of several candidates shared across sites, and keeps the two PT endpoints in sync with a radix trie over packet-direction prefixes (normalized prefix matching, trace mutation).
    - **Lightening the Load** (Khajavi & Wang, NDSS 2026): clusters traces into (k, l)-diverse anonymity sets, starts every load on conservative global regularization parameters, and switches to lighter per-set parameters at fixed "safe" times chosen by an early classifier.
  - Brief §5.2 constraints: add-only; templates must dominate their members, with a fallback when a flow outgrows its template; set-level leakage is disclosed; the knobs are K, pool size and delay budget; templates come from our own traces.
  - Two differences from Tor shape the adaptation:
    1. Our packets have lengths, not fixed cells.
    2. Our two ends each shape one direction (client up, exit down).
  - **What our m0 traces showed** (terminal-only calibration before any design was fixed, not saved):
    - A visit's timing jitters a lot from one visit of the same site to the next. A time-slot template that dominates *every* member trace costs about 3–12× the real bytes even for a set of one site.
    - Dominating each *slot* for a quantile of the members' demand costs about 1×, with a share of overflow cells.
    - Early traffic predicts the eventual anonymity set poorly: within the first second, exact-prefix and kNN routing found the right set for roughly 40–70 % of held-out traces, depending on K (chance 17–50 %).
    - The semantic `group_hint` sets (lang / distro / code / reference) would need roughly 10× the padding of traffic-based sets.
- **Decision** (Mode 2 = "**Chameleon-inspired many-to-many morphing with radix-trie template synchronisation**"):
  1. **Cells, not packets.** In Mode 2 every frame the shaper writes is a *cell*: a 1426 B frame, i.e. a 1448 B TLS record that fills one TCP segment. This applies to DATA chunks, PAD and CONTROL alike. The observer sees only counts and times of equal-size packets. (Tor cells → our frames.)
  2. **Time-slot schedules.** Both ends keep a slot clock (`slot_ms`) from the page load's start, the first real data after idle. At each slot start an end writes that slot's cells for its own direction, filled first-in first-out with queued real bytes and padded otherwise.
  3. **Demand under a delay budget D.** A trace's demand in slot k is the number of cells needed to carry the bytes of the previous D/`slot` slots, spread evenly. If an end sends at least that many cells every slot, no real byte waits longer than D. FIFO is optimal for equal deadlines.
  4. **Anonymity sets** are K sites with similar demand. We take the exhaustive minimum, over all partitions of the 12 monitored sites into equal sets of K, of the mean relative padding of each set's template, computed on all m0 rounds. The output is `artifacts/mode2/sets_K<k>.json`, with the set compositions, the cost of the `group_hint` grouping for comparison, and whether leave-one-round-out data gives the same partition.
  5. **Templates (many-to-many):**
     - In each set, every member site's traces are dealt at random (seeded) into P subsets.
     - Template (set, p) is the per-slot `quantile` (method "higher") of the demand of the traces in subset p, per direction.
     - Each template is shared by all K sites of its set, and each site maps to P templates.
     - Every template slot covers at least the `quantile` share of its members' demand. With `quantile` 1.0 (the default) every training trace is dominated in every slot. The share of member traces dominated in *every* slot is reported, not assumed.
     - This refines the plan's "dominating ≥ a quantile of member traces" (BUILD_PLAN 8.4). A per-trace quantile was too expensive on our traces (see Context).
     - Coverage is a sweep knob (0.9 / 1.0). Probes under destination routing showed that the forced cells of a lower coverage mirror the site's own traffic: coverage 0.75 → within-set 0.947, coverage 0.9 → 0.81, coverage 1.0 → 0.333 = 1/K, at roughly 1.5× / 3.5× / 9–12× bandwidth (terminal probes, K = 3, P = 1).
  6. **Routing: by destination, with the trie as the fallback.** *User decision, 2026-12-14, after the probes below.*
     - The client already knows which site it is connecting to: the SOCKS5 CONNECT carries the hostname, and the hostname never goes on the wire.
     - For a site in the book, the client takes that site's anonymity set and draws one of its P templates at random, seeded by (`seed`, session nonce): many-to-many. The load follows the template from slot 0 at both ends. The template id travels to the exit in `CONTROL{op:"template"}` (P9).
     - For a site **not** in the book (background browsing), the client can't name a set. Every such load follows one **global schedule** for `decide_ms`: the per-slot quantile over all sites' traces, as in Lightening's global parameters. At `decide_ms` the **radix trie** picks the template from the client's view of the real traffic so far: its own real up bytes plus the real down bytes the exit has delivered. The decision time is fixed, so it leaks nothing (Lightening's single-shot rule).
     - Why not the trie for every load (the plan's mechanism): on our m0 traces, early prefixes predict the anonymity set poorly. Exact-prefix and kNN routing within the first second found the right set for roughly 30–40 % of held-out traces at K = 3 (chance 25 %).
       - The only strong prefix signal was the exact size of the client's first packet, which encodes the destination hostname's length: 67–75 % site accuracy at most. Any byte quantization destroyed it.
       - In the simulator at K = 3, P = 2, D = 250 ms, coverage 0.75, trie routing sent 32 % of traces to their own set. The retrained attacker reached top-1 0.650 (within-set 0.794 vs 1/3) at a bandwidth overhead of 5.38. Routing by destination gave top-1 0.947 at 1.53.
       - These are terminal probes of the simulator before this decision; the sweep re-measures every configuration, including `routing: trie` as an ablation.
  7. **Radix trie over normalized direction prefixes** (the fallback router).
     - The key is the client view as direction runs, each normalized to a symbol `direction × (1 + log2 byte bucket)` (`prefix.base_bytes`, `max_bucket`), with at most `prefix.symbols` symbols. Byte buckets replace Chameleon's packet counts, because our packets aren't fixed-size and TCP splits frames.
     - Each training trace inserts its key with its template id. Subtrees with fewer than `min_support` traces are pruned.
     - Lookup takes the deepest supported node, and the template is drawn in proportion to its support there. Ambiguous prefixes therefore mix templates across sets, as Chameleon's random choice among candidates does.
  8. **Overflow is accounted, never dropped.**
     - If queued real bytes would exceed D, the end sends extra cells at once ("forced" cells). This leaks the excess, and the leak is counted.
     - After the template's last slot, any further real data runs on the **regularized tail**: constant-size cells at `tail.rate_hz` per direction while data is queued, then padded up to a multiple of `tail.quantum` cells (Tamaraw-style).
     - Full-template morphing: an end keeps sending its template cells until the template ends, even after its real data is done.
  9. **Delay ≤ D for every real byte** by construction, and D ≥ `slot_ms`.
  10. **Adopted vs adapted.**
      - Adopted:
        - many-to-many random mapping onto targets shared across sites, from Chameleon;
        - trie synchronisation over prefixes, from Chameleon;
        - anonymity sets with a global-then-local schedule and a fixed switch time, from Lightening the Load;
        - supersequence and regularized-tail principles, from Walkie-Talkie / Tamaraw.
      - Adapted:
        - Tor PT bridge → our HTTPS tunnel's two ends;
        - cells → fixed-size frames;
        - direction-only prefixes → byte-bucketed direction runs;
        - Chameleon's implicit dummy-packet signal → an explicit CONTROL message inside TLS;
        - trie routing of every load → routing by destination for sites in the book, the trie for the rest (point 6);
        - HiLoD candidate selection and trace mutation → not used: our targets are per-set quantile schedules, not single traces.
- **Simulation protocol (ADR-008, `cipherpeek.eval.simulate`):**
  - Mode 2 is applied to recorded m0 traces.
  - Every trace is shaped with a template book (global schedule, templates, trie) built **without its own round**, so every simulated trace is new to the defense, as in live use. Sets come from all rounds (point 4 reports their stability).
  - Destination routing uses the trace's site label, standing in for the destination the live client connects to. The attacker never sees it.
  - Approximations, all stated in the result files:
    - real bytes are counted in m0 payload bytes (Mode 2's cell headers are ignored);
    - the m0 arrival times are fixed (open loop), so a delayed request doesn't delay its response, and the simulated TO is a lower bound;
    - cells of a slot leave back to back at the slot start;
    - the template sync is instantaneous.
  - The attacker is RF + XGB with Exp 2's tuned nested LORO on the simulated traces; the stronger one is reported.
  - **The Pareto front uses the overall 12-way top-1 of the strongest attacker against the mean BO over sites.** EXPERIMENTS §4 names within-set accuracy, which is relative to 1/K and can't be compared across K. That is fixed here, before the sweep runs. Within-set accuracy vs 1/K and set-level accuracy are reported at every point.
- **Consequences:**
  - Mode 2 traffic is equal-size packets on a schedule. Mode 2 is recognisable, but the page should be harder to name (`THREAT_MODEL.md` §7).
  - Each end needs a slot timer and a release queue (P9). That gives the first non-zero shaping delay (≤ D) and a `template` CONTROL op.
  - The template book's id goes into the Mode 2 config id, so traffic shaped by a different book gets a different mode tag.
  - What leaks, and is measured: the chosen template (≈ the set), forced cells, and the tail.
  - A load to a site in the book starts on a set template, and a load to any other site starts on the global schedule. An observer can tell the two apart. Since the book is public (Kerckhoffs), that reveals "one of the book's sites", which matters in the open world (`THREAT_MODEL.md` §7). Exp 3 is closed world.
  - P9 needs a destination → set table at the client, built from `configs/sites.yaml` (operator-side; the book itself carries set indices only).
- **Evidence** (`results/exp3_sim/`, git `9493958`, m0 monitored data_hash `af6d29b5…`):
  - **Sets** (`sets.json`): exhaustive partitions costed with one template per set (coverage 1.0, D 250 ms). The mean relative padding is K2 8.083, K3 10.887, K4 16.271 and K6 29.007. The `group_hint` grouping at K3 would cost 44.060. Leave-one-round-out data picks the same partition for every K.
  - **Simulator validity** (`sim_validity.json`): Mode 1 simulated on the m0 traces vs the LIVE Mode 1 dataset (`m1-62992b9a`), same attackers:
    - retrained, nested LORO top-1: RF 0.9944 sim vs 0.9889 live; XGB 0.9694 vs 0.9750;
    - not retrained (trained on m0): RF 0.5556 vs 0.5278; XGB 0.1583 vs 0.1583;
    - trained on simulated Mode 1, tested on live Mode 1, pooled top-1: 0.9833 for both RF and XGB;
    - BO total (mean over sites of per-site median change vs m0): 0.5080 sim vs 0.4797 live.
    - The simulator reproduces the one defense we have measured live closely. It is still an approximation (`APPROXIMATIONS`).
  - **Sweep** (`pareto.json`, `pareto.png`): 72 grid points (K × P × D × coverage) + 3 ablations, 360 monitored traces each, strongest of RF / XGB. On the 13-point front:
    - **knee K3-P2-D500-q1** (the user's primary point): top-1 0.333 ± 0.029, within-set 0.333 vs chance 0.333, set-level 1.000, BO 6.57, open-loop TO 0.024, forced cells 0.2 %;
    - **lowest BO K2-P4-D500-q0.9**: top-1 0.697 ± 0.028, within-set 0.697 vs 0.5, BO 2.39;
    - **most private within 500 ms K6-P4-D500-q1**: top-1 0.161 ± 0.046, within-set 0.161 vs 0.167, BO 14.64.
    - Coverage 1.0 points sit at about chance within their sets. Coverage 0.9 halves the cost but leaks (forced cells 1.6–10 %).
    - Ablations at K3-P2-D250-q1: every load routed by the trie gives top-1 0.436 at BO 25.66 (34 % routed to their own set; with a 1000 ms decision, 0.344 at 30.71). Coverage 0.75 gives 0.875 at 1.47. Both are dominated by destination routing.
  - **Books** (`cipherpeek mode2 build`, `artifacts/mode2/templates_{273e37b1,78c3e045,4611ba0e}.json`): coverage-1.0 templates dominate 100 % of their training traces in every slot; coverage-0.9 templates dominate 0–56 %. Templates last 42–511 slots (2.1–25.6 s), and every load that draws one lasts at least that long on the wire.
  - **Mode 1 reference (LIVE, Exp 2):** the retrained attacker's top-1 on Mode 1 is 0.9889 (RF) / 0.9750 (XGB) at BO 0.48.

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
- **Status:** Accepted (parity checked in P5, 2026-12-13).
- **Context:** Viewers need a visible (headed) browser, while collection is automated. Playwright's default headless mode uses a separate "headless shell" binary whose traffic can differ.
- **Decision:** Use full Chromium (`channel="chromium"`) for both: new headless mode for collection, headed for the demo, with identical flags and prefs through one shared launcher. P5 measures headed-vs-collection parity on held-out visits. If parity is poor, either collect headed or fine-tune (a new ADR).
- **Outcome (P5):** parity is good enough: no recollection or fine-tuning. Evidence: `results/phase5/parity_check.json` (LIVE, git `3da6750`, 72 parity traces, 12 monitored sites, collected 12:49–13:07 UTC, Chromium 160.0.8195.19), rounds alternating headed / headless (H L L H H L) in one session.
  - **RF final:** headed 34/36 correct at τ (2 unknown, 0 wrong site; top-1 36/36); headless control 36/36. The drop (0.0556) is below the pre-registered `flag_drop` 0.10, so the check is **not flagged**.
  - **The other models:** RF early 33/36 vs 33/36; XGB final 34/36 vs 35/36; XGB early 35/36 vs 34/36. No model named a wrong site in either group.
  - **Traffic:** headed / headless median ratios are 0.94–1.07 for packets and bytes on every site except ubuntu's upstream bytes (0.47). ubuntu's upstream volume is bimodal in the m0 training data too, so 2 of 3 headed visits landing in the low mode isn't attributable to the browser mode (n = 3).
  - **Attempts:** headed 36 OK of 39, headless 36 OK of 38 (quarantined: late_start / cut_before_load, mostly ubuntu, as in P3).

## ADR-012 — Collection visit & browser noise configuration (P3)
- **Status:** Accepted (P3, 2026-12-13).
- **Context:** DATASET §2–§3 planned a fixed dwell after `load` and a list of noise-disabling flags. Testing the real Chromium 160 / Playwright 1.66 in P3 showed:
  1. Chromium honours only the **last** `--disable-features` switch, and Playwright passes its own list first. A second list silently re-enabled Playwright's suppressions, which cover startup noise (`NetworkTimeServiceQuerying`, `PreconnectToSearch`, `AimEnabled`, `OptimizationHints`). Proof: `HttpsUpgrades`, in Playwright's list only, came back and `http://` navigations were upgraded. The P2 probe passed two lists; that explains its 2–4 packets before navigation.
  2. With Secure DNS in its default automatic mode, an idle browser (no navigation) sent DNS-over-HTTPS probe queries from ~5 s after launch, repeating every few seconds, as **direct** connections that bypass the proxy. They failed only because the host-resolver rule blocked resolving the DoH server's name. This happens because Chrome auto-upgrades when the system resolver is a known DoH provider, so it depends on the network. The pref is a *Local State* pref: setting it in `Default/Preferences` had no effect.
  3. New headless mode sends the UA `HeadlessChrome/<v>`, headed sends `Chrome/<v>`; the client hints are identical. The demo browser is headed (ADR-011), so sites could serve the two different pages.
  4. Trace length varies a lot by site (probe: mean 0.6 s to 26 s; some sites run into the 30 s cap). Any fixed dwell is either too short for slow sites (the browser close joins the trace) or wastes time on fast ones.
- **Decision:**
  - The single launcher (`cipherpeek.collector.browser`) passes **one merged `--disable-features`**: Playwright's defaults, then ours. A preflight at every session start reads `chrome://version` and fails if the last copy drops any feature an earlier copy lists. It also checks that every configured flag is present and that the prefs are applied (`chrome://prefs-internals`).
  - **Secure DNS off** via Local State `dns_over_https.mode = "off"`.
  - **Headed UA in both modes:** derived from the native UA by the preflight (`HeadlessChrome/` → `Chrome/`).
  - **Adaptive dwell:** the browser stays open after `load` until the observer reports the armed recording finished (idle gap after the page's last packet, or a cap). Bounds: at least `dwell_min_s` after `load`, at most `dwell_max_s` (> `max_trace_s` + `idle_gap_s`) after navigation. A browser closed while the trace is still recording gets `close_in_trace`.
  - **Quality rules** (DATASET §5) add `close_in_trace`, `noise_start` (measured against the browser *launch* time, with a tolerance), `late_start` (a fragment of the load was discarded before the trace began), `cut_before_load` (the segmenter closed the trace ≥ `idle_gap_s` before `load`), `tunnel_reconnect` and `capture_drop`. Cap-hit traces are kept with the flag `cap_hit`, because the live pipeline cuts at the same cap.
  - **Site approval from evidence:** a probe (the real visit + quality rules, 3 visits per candidate, no retries). It recommends replacing a site that fails any visit or hits a cap (persistent streaming or autoplay media).
- **Consequences:**
  - A Playwright upgrade that changes its default feature list fails the preflight loudly; copy the new list into `configs/collector.yaml`.
  - The demo must launch through the same launcher, or its UA and flags would differ from training.
  - A visit takes about trace duration + `idle_gap_s` + ~4 s; the full m0 run is several hours.
  - The probe adds a few minutes per candidate set but replaced two sites before any data was collected (gitlab, nasa).
- **Evidence:**
  - `results/phase3/site_probe.json`, run `20261213T072105Z` (43 candidates × 3). 117/129 visits passed. No trace started before navigation: `start_offset_s` min 0.0035 s over 123 recorded traces (P2: 2–4 packets 0.01–0.06 s *before* `goto`). One w3c trace started 2.58 s after navigation (its first fragment was discarded as short), which led to the `late_start` rule (collector schema 2).
  - `results/phase3/site_probe_code_spares.json` (5 × 3), 15/15.
  - `results/phase3/leakcheck.json` (git `daee475`, 32 approved sites + an idle browser): **PASS**. 310 TCP connects, all to the SOCKS proxy (306 SOCKS5 handshakes); 0 direct sockets, 0 QUIC sessions, 0 UDP datagrams (87 UDP route probes, which send nothing), 0 host DNS lookups; the idle browser made 0 requests; 32/32 visits loaded. An earlier run of the same check (before the Secure DNS and parser fixes were final) also had 0 non-proxy connects and showed only page-requested `reporting` (2 sites) and one ad-script request on bbc as non-page annotations.
  - Pilot `results/phase3/pilot/report_pilot-m0.json` (3 sites × 3 visits, tag `pilot-m0`): 9/9 OK, files intact; its index lines (`data/index.jsonl`, tag `pilot-m0`) show traces starting 0.0045–0.019 s after navigation and no skipped fragments.
  - Full m0 run (`results/dataset/report_m0.json`, data_hash `54f5a23c…`): 560/560 slots OK in 587 attempts, ~2 h. Quarantined: late_start 14, cut_before_load 9, nav_error 3, no_segment 1. All are slow or stalled loads that split the trace at the start or mid-load; they were retried. ubuntu accounts for 11 of the 27. A terminal-only diagnostic after the run (4 loads, request timings; not saved) showed one of ubuntu.com's own scripts taking 11.96 s in one load, so the stall is the site's server, not the tunnel. No `close_in_trace`, `noise_start`, `tunnel_reconnect` or `capture_drop` occurred, and only 1 OK trace hit a cap (`flags_on_ok_traces`).
  - Unit tests `tests/unit/test_collector_*.py`.

## ADR-013 — Features, attacker models, splits and thresholds (P4)
- **Status:** Accepted (P4, 2026-12-13).
- **Context:** P4 builds the shared feature extractor, the attacker models and the first two experiments. Four constraints shaped it:
  1. `models` may not import `collector`, but needs the labels in the index.
  2. The live "unknown" rule needs a model that knows an `unmonitored` class, plus a threshold.
  3. Early prediction needs an `n` that training and live use can't disagree on.
  4. Results must regenerate identically.
- **Decision:**
  1. **The index read side moves to `cipherpeek.common.index`** (`IndexRecord`, `read`, `select`, `trace_file`, `data_hash`); the collector keeps the write side and re-exports the schema. New threat-model checks: `capture`, `features` and `observer` never import it (static + fresh-interpreter). The m0 `data_hash` is unchanged.
  2. **The feature set is versioned code, not config:** 84 features in 8 groups (ARCHITECTURE §12). `FEATURE_VERSION = FEATURE_ALGO + hash(constants + names)`, guarded by a golden-vector test. Only the `timing` group reads `t`.
  3. **The registered models are open-world** (12 sites + `unmonitored`): a `final` and an `early` model per algorithm. Closed-world models exist only inside Exp 1's folds.
  4. **`early_n` = 50 = the segmenter's `min_packets`**, so every kept segment reaches it. It lives in `configs/models.yaml` and is recorded in the early model's meta, and live reads it from there. This amends the plan's "n from `configs/live.yaml`", because a second copy could drift.
  5. **Open-world folds test on every trace of unmonitored group i** (all rounds, still unseen sites) and train on neither round i nor group i (EXPERIMENTS §2.3). Testing only round i of group i would leave 8 background traces per fold.
  6. **Search:**
     - 12 configurations per (algo, variant), seeded;
     - closed world scored by inner mean top-1, open world by pooled inner AUPRC;
     - fits are single-threaded and run in one parallel batch, so results don't depend on the process count. Measured single fits on m0 took about 1 s (RF) and 0.5 s (XGB), so the budget went from the planned 8 to 12.
  7. **Thresholds:** Exp 4 picks τ per outer fold on its inner folds and scores the test fold at it (honest). The **deployed** τ (model meta) is picked by the same rule on the open-world folds of all rounds (`cipherpeek train`).
  8. **Exp 1 carries a shuffled-label control,** because a perfect closed-world score deserves a check that the pipeline can't learn labels from anything but the features.
  9. **The artifact scan treats binaries correctly:**
     - text files: hostnames + URL patterns;
     - parquet: its decoded text;
     - pickles: hostnames only, since 3-byte patterns like `://` occur by chance in compressed or binary data (a zstd feature cache matched `://` by chance).
- **Consequences:**
  - The live observer (P5) loads models through `configs/live.yaml` and gets τ and n from the meta.
  - A feature change needs a version bump, a golden regeneration and retraining.
  - Results reproduce exactly from stored traces.
- **Evidence:**
  - `results/exp1/metrics.json` (LIVE, git `d4191c1`, data_hash `af6d29b5…`, 360 monitored traces, feature `1-76cb6a8f`, segmenter `1-9fc426e9`):
    - top-1 mean ± std over 5 LORO folds: RF full 1.0000 ± 0.0000, no_timing 1.0000 ± 0.0000, early 0.9972 ± 0.0062; XGB full 0.9944 ± 0.0124, no_timing 0.9944 ± 0.0124, early 0.9778 ± 0.0232;
    - shuffled-label control: RF 0.0889 ± 0.0497, XGB 0.0944 ± 0.0301 (chance 0.0833).
  - `results/exp4/metrics.json` (LIVE, git `5d6b1f0`, data_hash `54f5a23c…`, 560 traces): pooled AUPRC RF full 0.9970, early 0.9654; XGB full 0.9963, early 0.9777. Background sites flagged at τ with full features:
    - RF: fedora, 10 of 10 traces, as codeberg;
    - XGB: xkcd, 10 of 10 as go, and bbc, 1 of 10 as ubuntu.
  - `results/perf/inference_latency.json` (git `d4191c1`), extract + predict per trace, p50: RF final 10.14 ms, XGB final 0.33 ms.
  - **Reproducibility:** Exp 1 and Exp 4 were each run twice; the JSON was identical except `created_at` / `git_sha`, and the figures were byte-identical. Retraining reproduced the same model ids.
  - Unit tests: `tests/unit/test_features_*.py`, `test_models_*.py`, `test_eval_*.py`. Threat-model tests: `tests/threat_model/test_feature_inputs.py`, `test_no_forbidden_in_artifacts.py`, `test_import_boundaries.py` (label index).

## ADR-014 — Live inference, replay and the demo launcher (P5)
- **Status:** Accepted (P5, 2026-12-13).
- **Context:** P5 turns the observer into a live attacker and adds the demo's fallback. Five constraints:
  1. the observer may never read the label index (THREAT_MODEL §5.6), yet replay must play chosen traces;
  2. a model swap must never mix two models inside one page load;
  3. model compute must not disturb capture or segmentation;
  4. NFR-1's latency must be reported honestly, although the cut itself lags the silence by design (ADR-004);
  5. the demo browser must behave like the collection browser (ADR-011/012).
- **Decision:**
  1. **Default live model: RF** (`configs/observer.yaml` → `inference.default_model`). Both algorithms fit the budget offline (p50 RF final 10.14 ms, XGB 0.33 ms; `results/perf/inference_latency.json`). Exp 4 ties them on AUPRC, but RF has the lower FPR at τ, most of all for the early model (RF early 0.1100 ± 0.0962 vs XGB early 0.2000 ± 0.2271; `results/exp4/metrics.json`), and early predictions are what the audience sees first. XGB stays one `POST /model` away.
  2. **Preload, check, never fail on models.** Every `configs/live.yaml` pair loads through `registry.load` with the running versions. An entry that fails is reported in `/models` and never used, so capture and recording keep working (e.g. on a fresh clone). The service refuses a bank checked against another segmenter.
  3. **Bind the pair at segment start.** A swap applies from the next segment, so the early and final predictions of one load always come from the same pair.
  4. **Early at n, final at cutoff, inline.** The early model predicts once the open segment holds its meta's `truncate_n` packets; the final model predicts when a kept segment closes. Predictions run inline in the event loop (measured in milliseconds); the capture queue absorbs packets meanwhile, and a model error is counted, never fatal. Every kept segment is predicted, including a follow-up after the load: the demo launcher closes the browser once the load is cut, so follow-ups are rare, and `eval live-e2e` counts them.
  5. **Latency = trigger → WebSocket hand-off,** measured in the observer (`latency_ms`). The cut's own delay after the silence deadline is reported separately (`cutoff_lag_ms`), not hidden inside or left out.
  6. **Label-free replay.** A playlist holds `traces/...` paths only (strict schema). Operator-side `cipherpeek demo playlist` reads the index and writes it.
     - Virtual clock: times start at 0, and each later trace starts `gap_s` (> `idle_gap_s`) after the previous one, so each trace is cut as exactly one segment. `now()` is capped at the next packet, so a tick can't cut early.
     - The live capture keeps running during replay (counted, not segmented), so the container stays healthy.
     - A switch finishes the open segment (`eof`) and starts a fresh segmenter with continuing ids. Recording is refused while replaying, and a switch is refused while recording.
     - API playlists are plain names inside `replay.playlist_dir`. Host-only replay binds 127.0.0.1.
  7. **Demo launcher = the collection launcher, headed.** `demo visit` reuses `collector.run.open_session` (preflight, clock offset) and `Launcher(headless=False)`. Its dwell ends when the observer's segmenter has closed a kept segment since the visit began (`/status` counters), within the collection dwell bounds. It arms no recording and passes no label.
  8. **Parity design (ADR-011's check).** Rounds alternate headed and headless in one session (H L L H H L, `scripts/collect_parity.sh`), so drift since the m0 collection hits both groups alike. Lines are `kind: parity` under `parity-m0` and record `headless`. The flag rule (`parity.flag_drop` = 0.10 on the primary final model's correct-at-τ rate) was fixed before the data was collected.
- **Consequences:**
  - The dashboard (P6) gets every message it needs from one WebSocket: packets, segments, predictions, and model/source changes, each tagged `live` or `replay`.
  - A replayed trace's predictions equal the offline predictions for that file (unit test), so replay is a faithful fallback, clearly labelled.
  - The index gained an optional field (`headless`). Old lines read as `null` and no `data_hash` changed.
- **Evidence:**
  - **Live end to end:** `results/phase5/live_e2e_m0.json` (LIVE, git `39db18f`, 12 headed visits, one per monitored site, RF). Final: 11 of 12 correct at τ, 1 unknown (rust: top guess go at p 0.16), 0 wrong site, truth in the top-3 12 of 12. Early: 9 of 12 correct, 3 unknown, 0 wrong site. No extra kept segment after any load.
  - **Live latency:** `results/perf/live_latency.json` (same run; observer in the Docker Desktop VM, Linux aarch64, 12 CPUs). Early: n 12, p50 22.57 ms, p95 27.79 ms, max 27.92 ms. Final: n 12, p50 28.90 ms, p95 63.94 ms, max 106.11 ms. All 24: p50 27.11 ms, p95 29.41 ms.
    - **p95 is within the 100 ms target for both stages; one final (bitbucket, 5271 packets) took 106.11 ms.**
    - Cutoff lag p50 311.4 ms, p95 355.8 ms: the 0.25 s tick lag plus the 0.1 s tick interval, by design.
    - Live calls take longer than the offline benchmark (`results/perf/inference_latency.json`, RF final p50 10.14 ms). A terminal-only check in the container (not saved) timed warm, back-to-back RF predictions like the offline figure. So the extra time comes from predicting "cold", once per page load after seconds of idle.
    - **Fix plan if the max matters:** switch `inference.default_model.algo` to `xgb` (offline p50 0.33 ms; Exp 4 AUPRC 0.9963 vs RF 0.9970; FPR at τ higher, mostly for the early model). Or move predictions to a warm worker thread. Re-measure with `cipherpeek eval live-e2e` (P11).
  - **Parity:** ADR-011 outcome above.
  - **Replay:** unit tests (`tests/unit/test_observer_replay.py`: replayed predictions equal offline predictions; segments equal the stored traces) and integration (`tests/integration/test_live_inference.py`: replay in the container, recording refused, back to live). Host-only replay was checked by hand with the stack down (0 containers): `observer serve --source replay` streamed early + final predictions labelled `replay` for a 3-trace playlist.
  - **Tests:** `make lint test` 388 passed; `make test-int` 19 passed (P5 added `test_live_inference.py`: 3).

## ADR-015 — Console, dashboard and Act 1 (P6)
- **Status:** Accepted (P6, 2026-12-13).
- **Context:** The dashboard has to run Act 1 on a projector, honestly. Five constraints:
  1. it shows the attacker's view and the operator's ground truth side by side, without ever handing a label to the observer (THREAT_MODEL §5.6);
  2. demo visits must use the browser that collected the training data (ADR-011/012), and Playwright's sync API is single-threaded;
  3. any component can be down during a demo;
  4. no number may appear before it is measured (CLAUDE.md rule 2), including BO/TO;
  5. it must read from about 3 m, at 1920×1080 and 1366×768, with no CDN.
- **Decision:**
  1. **One console process, one UI WebSocket.** It forwards the observer's stream in order (pending packets are flushed before any other message), re-batches packets at ≤ 20 Hz and polls client/exit/observer at ~2 Hz. Display thinning (evenly spaced) is counted in every packet message. Each UI client has a bounded queue, so a slow tab loses messages, never the console. A component that is down is `null` + an error, never an exception.
  2. **Ground truth stays on the console side.** A visit announces its site at launch; a replay's trace id is joined with the index in the console. Each is bound to the next `segment_start` (re-armed past a discarded segment only while its visit or replay item is active). The console sends the observer only `POST /model` and `POST /source` bodies, which carry no labels (`tests/threat_model/test_console_label_free.py`, mutation-checked).
  3. **Visits on one worker thread.** The thread owns the Playwright session (`open_session(headless=False)`, kept between visits so the preflight runs once) and runs `demo_visit` one at a time. `demo_visit` gained a `progress` callback (waiting, launching, loaded, closing) for the UI. A failure ends that visit and rebuilds the session. The busy flag clears before the final event, so "done" means a new visit may start.
  4. **Gauges from measured data only.**
     - BO = client counter deltas between launch and close (both directions), so 0 in Mode 0 by construction.
     - TO compares the visit with a **measured** per-site median: `cipherpeek eval baselines` → `results/baselines/page_load_m0.json` (median m0 Navigation Timing load over the 560 OK m0 traces, with provenance).
     - The visit records its tunnel mode. In Mode 0 the TO caption says the number is only site/network variation, because a viewer would otherwise read it as the tunnel's cost (rehearsal finding).
  5. **Data-driven controls.** Mode buttons come from the client's new `supported_modes`; attacker/model buttons from the loaded `/models` pairs (defense-aware maps to `m<mode>`). Phases 7 and 9 need no UI change to enable them.
  6. **Visual direction A · Seismograph** (the user's pick from three):
     - the waveform is the hero, with each guess pinned onto the page load it was made from;
     - colours: navy ink, amber out / azure in (always with ▲/▼), magenta only for REPLAY;
     - fonts: B612 (Airbus cockpit-display legibility) for the UI, Barlow Condensed only for the verdict and wordmark, B612 Mono for labels and chips;
     - numbers use B612 with tabular figures, because B612 Mono's full-cell decimal point read as a space ("0. 822") in the first screenshots.
  7. **Results view from files.** `configs/console.yaml` lists files and JSON pointers, never values. Each value shows its `<file>#<pointer>` source and the card shows the file's provenance label.
- **Consequences:**
  - Act 1 runs from the dashboard. Acts 2/3 need only new models and modes (P7/P9): the attacker switch, gauges and replay are already wired.
  - The viewer waits for the whole visit: a quiet tunnel first (`idle_gap_s` + margin), then the browser launch, the load and the cut. In the rehearsal the final guess appeared 7.35–13.39 s after the click (`results/phase6/act1_rehearsal.json`).
  - The headed demo browser opens on the Mac's main screen. Where it opens relative to the projector is a P11 demo-setup item.
- **Evidence:**
  - Unit + threat-model tests: `tests/unit/test_console_stream.py`, `tests/unit/test_console_api.py`, `tests/threat_model/test_console_label_free.py` (`make test`: 424 passed; `make test-int`: 19 passed).
  - Screenshots of every state, with no browser console errors or warnings (`scripts/dashboard_screens.py`; the committed set is now `docs/screenshots/replay-*` and `results-*`). The states are idle, live load, final, unknown (w3c, a background site: UNKNOWN, ground truth "correct: not a monitored site"), replay, component disconnected and results.
  - **Act 1 rehearsal** (`results/phase6/act1_rehearsal.json`, LIVE, git `78101af`, 3 site-picker visits): github 93 %, rust 77 %, debian 65 %. All three were final verdicts matching ground truth, with 0 browser console errors.

## ADR-016 — Shaping engine, live mode switching and Mode 1 (P7)
- **Status:** Accepted (P7, 2026-12-13).
- **Context:** Phase 7 adds the first defense. Five constraints:
  1. Defenses only add bytes, packets or delay; they never drop or reorder real data (CLAUDE.md rule 5).
  2. Modes switch live, without restarting the browser or the tunnel.
  3. Mode 0 must not change: the m0 dataset and models were made before the refactor.
  4. Idle-gap segmentation (2.5 s) must keep working in defended modes.
  5. A defense-aware attacker must be trained on exactly the traffic it faces.
- **Decision:**
  1. **One shaper per session and end** (`cipherpeek.tunnel.shaper`), between the mux and the TLS writer. Every frame goes through `Shaper.send`, which hands it to the current policy and writes the resulting wire frames at once, in order. Sending is synchronous, so a policy swap always lands on a frame boundary. Policies (`cipherpeek.tunnel.policies`) are stateless and shared by all sessions: `Mode0Passthrough` (the identity) and `Mode1NaivePadding`.
  2. **Mode switching over CONTROL** (`cipherpeek.tunnel.control`):
     - `PUT /mode` swaps the client's policy at once and sends `{"op":"set_mode","seq","mode","config_id"}`. The exit swaps only if it supports the mode **and** its own config id for it matches, then acknowledges in the new mode. Otherwise it answers `ok:false` (`unsupported_mode` | `config_mismatch`) and keeps its mode, and the client reverts.
     - The PUT returns once the ack arrives: 409 means unavailable or refused, 504 means no ack within `shaping.control_ack_timeout_s` (the client keeps the new mode).
     - Every session starts in Mode 0 at both ends. After a reconnect the client sends its mode first, synchronously, before any OPEN, so no stream on the new session runs in the wrong mode.
     - `/status` reports `mode_client`, `mode_exit`, `config_id`, `mode_tag` and `synced`. The exit's `/stats` reports the mode tag of each session.
  3. **Mode 1 = bucket padding + Poisson PAD frames** (`configs/tunnel.yaml` → `shaping.mode1`):
     - Every frame is padded up to the next of the buckets 512 / 1024 / 1426 B. 1426 B is the largest frame that fits one packet (§5). DATA above 1426 B is split into ≤ 1416 B payload chunks first, with FIN only on the last.
     - PAD frames of a uniformly random bucket size follow a Poisson process at 20 per second per direction while active.
     - Mode 1 never holds a frame back. Its parameters are a deliberately naive point, chosen before any Mode 1 data existed; Exp 2 measures what it does.
  4. **Activity = application data.** A direction's end is active for `active_window_ms` (500) after a stream was opened (OPEN/OPEN_OK) or DATA with payload was sent or received at that end. Teardown (FIN, CLOSE), WINDOW, CONTROL and PAD don't count. So a mode switch on an idle tunnel, or a browser closing, doesn't start a cover burst.
     - This refines ARCHITECTURE §6.3's "real data within the window"; it is the same rule at both ends.
     - Cover stops ≤ 0.5 s after the last data, well inside the segmenter's 2.5 s gap.
  5. **Cover only fills gaps.** A PAD frame is skipped while the TLS transport still holds unsent bytes, so cover never queues behind, or delays, real data (`cover_skipped` in `/status` and `/stats`).
  6. **Config id = sha256 of `{algo, params}`, first 8 hex digits.** `params` is the mode's `configs/tunnel.yaml` section; `algo` is the policy's behaviour version (`Mode1NaivePadding.ALGO = 1`). Traffic shaped by different code therefore never shares a mode tag, like the segmenter/feature versions (rule 3). The P7 Mode 1 tag is **`m1-62992b9a`**; the parameters are in `data/defense_configs/62992b9a.json`.
  7. **The defense's randomness is unseeded** (`random.SystemRandom`), because an observer must not be able to predict it. Experiments keep their fixed, recorded seeds; unit tests inject a seeded RNG.
  8. **Counters.**
     - `pad` and `dummy` bytes are counted per direction on both ends (`wire = real + pad + dummy`).
     - `*_delay_ms` is the shaping delay each end adds to what it sends. It is 0 in Modes 0 and 1 by construction; Mode 2 (P9) is the first mode that holds frames.
     - The collector records each visit's `shaping_delay_ms` (client up + exit down), `defense_config_id` and pad/dummy counter deltas. The console shows the same delay on the TO gauge.
     - **BO_live counts padding and PAD frames only.** The 10 B header of each extra chunk from splitting, and the per-record TLS overhead, count as "real". The offline BO from the traces (Exp 2) includes everything.
  9. **Defense-aware = the exact mode tag.** The console maps the aware attacker to the client's `mode_tag` (`m1-<id>`), not to `m<mode>`. A mode switch moves an active aware attacker to the new mode's model, or to the baseline (Mode 0, or no model loaded).
  10. **The collector puts the tunnel into the tag's mode.**
      - `collect run --mode-tag m1-<id>` switches live and refuses a tag whose id differs from the running tunnel's or from this checkout's `configs/tunnel.yaml`.
      - It writes the defense config file and re-applies the mode after a stack restart (`ModeMismatch`).
      - `pilot-m1-<id>` keeps a pilot apart, as `pilot-m0` did.
  11. **The demo browser's after-load traffic is tagged by the console.** The demo browser opens exactly one page, so anything it sends after that page load's segment is not a new page load.
      - That traffic is a site's late requests, then the close burst: TLS close_notify alerts are application data, so in Mode 1 they also start cover traffic.
      - It can form segments long enough to be kept and classified:
        - in the pilot, two close bursts of 78 and 51 packets;
        - in the first Act 2 rehearsal, a 77-packet github segment that started *before* the browser closed. Its verdict (ARCHLINUX 76 %) replaced the page's (GITHUB 99 %, match). A close-only tag had missed it.
      - So from the page-load segment on, every later segment of that visit gets a console-side `kind: after` truth. That holds while the visit runs, and for segments starting within `stream.close_burst_window_s` (3 s; 10 s since the P11 dry run, see ADR-019) of the browser closing.
      - The dashboard keeps the page's verdict, leaves these segments out of "Recent page loads", and labels them "after load".
      - The observer is unchanged and still label-free. The dataset is unaffected: a recording ends at the page load's cut, and the quality rules reject a trace that contains the close.
- **Known limitation: TCP can merge records.** What Mode 1 guarantees on the wire is that every TLS record is a bucket. A record normally travels alone as one TCP segment, but when the sender is congestion-window-limited the kernel packs queued records into MSS-sized segments.
  - Observed: 1 of 784 and 1 of 3095 up-direction packets in full-speed 1 MB / 4 MB uploads to the test origin. Downloads and page workloads were all on buckets. Terminal-only probe, not saved.
  - Pacing writes on the kernel's unsent queue would avoid it, but asyncio's SSL transport doesn't expose that cleanly, and it would add delay to a deliberately naive mode.
  - The integration test checks records strictly. The packet-level share on real page loads is measured in `results/phase7/mode1_size_hist.json`.
- **Consequences:**
  - The dashboard's Mode 1 button and Defense-aware button enable themselves (supported modes, loaded pairs).
  - Mode 2 (P9) plugs into the same shaper. It will add a release queue (and so a non-zero shaping delay) and a `template` CONTROL op.
  - Changing Mode 1's code means bumping `ALGO`, which makes a new tag and needs a new dataset.
- **Evidence:**
  - Tests: `tests/unit/test_shaper.py` (policy properties), `tests/unit/test_tunnel_modes.py`, `tests/integration/test_mode_switching.py`, `tests/live/test_mode1_browsing.py` (12/12 monitored sites load in Mode 1), and the console's after-load tagging in `tests/unit/test_console_stream.py`.
  - Mode 0 unchanged: `results/phase7/mode0_regression.json` (pass).
  - Mode 1 dataset `m1-62992b9a`: 460/460 OK in 472 attempts (`results/dataset/report_m1-62992b9a.json`); max shaping delay over its visits 0.0 ms (`results/exp2/overhead_m1.json`).
  - Packet sizes: up 89 290 of 89 300 and down 634 594 of 634 689 Mode 1 packets on a bucket size (`results/phase7/mode1_size_hist.json`).
  - **Exp 2** (`results/exp2/metrics.json`, closed-world top-1, mean ± std):
    - RF: 1.0000 ± 0.0000 on Mode 0 → 0.5278 ± 0.0295 on Mode 1 not retrained → 0.9889 ± 0.0152 retrained;
    - XGB: 0.9944 ± 0.0124 → 0.1583 ± 0.0158 → 0.9750 ± 0.0228;
    - shuffled-label controls 0.0833 (RF) and 0.0750 (XGB) vs chance 0.0833.
    - Naive padding stops an attacker who doesn't retrain, and an attacker who retrains gets almost all of it back.
  - **Act 2 rehearsal** (`results/phase7/act2_rehearsal.json`, LIVE, 4 dashboard visits, nothing restarted): baseline UNKNOWN on github and python; defense-aware github 79 % and python 93 %, both match; 0 browser console errors.

## ADR-017 — Mode 2 in the tunnel: cells, page loads, template sync and live points (P9)
- **Status:** Accepted (P9, 2026-12-14). Evidence is added at the end of Phase 9.
- **Context:** ADR-007 fixed the Mode 2 algorithm, and P8 measured it in a simulator. Running it live on both tunnel ends meets things the simulator abstracted away:
  - frames rather than packets;
  - a closed loop (a held request delays its response);
  - two clocks;
  - real hostnames;
  - a browser that closes after every visit;
  - live mode switching.
- **Decision:**
  1. **A cell is one TLS record of exactly 1426 B of frames** (`cipherpeek.tunnel.morphing`):
     - queued frames are packed first in, first out;
     - a DATA frame that doesn't fit is split, with FIN on its last piece;
     - the cell's last frame carries the remaining bytes as padding (`pad_len`), and an empty cell is one PAD frame;
     - one `write()` per cell (`Session._write_cell`) gives one 1448 B record = one full TCP segment;
     - there is no new frame type, and the receiver's decoder is unchanged.
  2. **The slot scheduler runs `cipherpeek.morph.engine`'s rules on the live clock:**
     - a frame is available to slot k if it was queued before slot k started;
     - `plan[k]` cells go first, then forced cells while the oldest queued frame has waited since slot k − d;
     - the regularized tail and its quantum come after the plan;
     - a property test checks that, with one-cell frames, the live scheduler sends exactly the engine's cells and kinds, slot by slot.
  3. **Page-load boundaries.** A new load (a new template) starts only with a **new stream (OPEN)** after the wire has been quiet (no frame sent or received) for `shaping.mode2.new_load_ms`, which is 2500 ms (= the observer's idle gap). Anything else rides the running template, or the tail once it has ended.
     - Found before collection: the browser's close burst (TLS close alerts on old streams, after the 2.5 s quiet that ends a trace) would otherwise have started a whole new template after every visit.
  4. **Routing** (ADR-007 point 6, as built):
     - The first OPEN's host (the host the browser asked SOCKS for) is mapped to a site (`configs/sites.yaml` URL host, `final_hosts`, subdomains), then to the point's set, then to `Book.pick_in_set` with a fresh `secrets` nonce per load.
     - Any other host follows the global schedule, and at `decide_ms` the trie picks from the client's view: its own real up frames plus the real down frames received.
     - The decision is made once. There is no re-matching (Lightening's fixed decision time).
  5. **Sync.** `CONTROL{op:"template", load, config_id, template, slot}`:
     - The client queues it ahead of the load's first frame (slot 0; template `global` for a trie load), and first in the decision slot for a trie load.
     - The exit starts its own clock for the load when slot 0's message arrives, about one slot plus latency after the client's, and plays the template's down row.
     - Frames the exit sends while no template plays ride its tail.
     - A message for another config id is ignored, and an unknown template is a protocol error.
  6. **Operating points are live variants.**
     - Every point in `configs/mode2_points.yaml` whose book exists in `artifacts/mode2/` (mounted read-only into the client and exit) loads at tunnel start, the primary first.
     - `PUT /mode {"mode":2}` selects the primary point, and `{"mode":2,"config_id":"<id>"}` selects any other, live.
     - The policy's config id = sha256 of `{algo: 1, params: {point, book id, sets, cell, new_load_ms}}`, first 8 hex digits. The tags are **`m2-794bb4c0`** (primary K3-P2-D500-q1, book `273e37b1`), `m2-8a00befa` (K2-P4-D500-q0.9) and `m2-3425320e` (K6-P4-D500-q1).
     - *Deviation from BUILD_PLAN 9.1 ("hot-reload"):* books load at tunnel start instead. All points are loaded at once, so switching between them is live; a new book needs `make up`.
  7. **Mode switches:**
     - Away from Mode 2: everything still queued goes out at once through the new policy, in order, with its hold time counted.
     - Between two Mode 2 points: the queue moves to the new point with its arrival times.
     - Into Mode 2 during traffic: the tail carries it until the next quiet gap and OPEN.
  8. **Counters.**
     - `*_held` counts the frames each end held back, and `*_delay_ms` sums their hold times. The gauge shows the mean hold per frame (Δdelay ÷ Δheld).
     - The collector stores `shaping_held_frames` and each end's view of the load (`mode2`: template, routing, cells by kind, max hold). Like every index field, this is operator-side.
     - The template id appears only in the operator line of the dashboard, never in the observer panel (`tests/unit/test_console_stream.py`). The observer can't receive it anyway: it never talks to the tunnel ends.
  9. **The segmenter cap is unchanged.**
     - Loads that draw the primary point's largest template (`s3p0`, about 21 200 cells) are cut at 20 000 packets and kept with the flag `cap_hit`; the live observer cuts them at the same place.
     - Raising the cap would change `SEGMENTER_VERSION` and invalidate every model.
- **Consequences:**
  - In Mode 2 every packet on the tunnel is 1448 B (integration test).
  - A load lasts at least its template, and page loads slow down in a closed loop, because every request waits for a slot. That is why TO is measured on the interleaved run.
  - Demo visits in Act 3 take as long as the template.
- **Evidence (LIVE, `results/exp3/metrics.json`, git `30b2395`, retrained attacker, nested LORO, mean ± std over folds):**
  - **Primary K3-P2-D500-q1** (`m2-794bb4c0`, 360 monitored traces, 5 rounds): top-1 0.5556 ± 0.0687 (RF; XGB 0.5389), set-level 1.0000, within-set 0.5556 vs chance 0.3333, BO 6.8234 vs m0. SIMULATED (P8) said top-1 0.3333 and BO 6.5698: the live gap is +0.2222 top-1, +0.2535 BO.
  - **K2-P4-D500-q0.9** (reduced, 144 traces, 3 rounds): top-1 0.8750 ± 0.0361, set-level 0.9931, within-set 0.8819 vs 0.5, BO 3.0694 (SIMULATED 0.6972 at 2.3882).
  - **K6-P4-D500-q1** (reduced): top-1 0.3333 ± 0.0955 (XGB), set-level 1.0000, within-set 0.3333 vs 0.1667, BO 15.9415 (SIMULATED 0.1611 at 14.6408).
  - **Why live leaks more than the simulator said** (per-site numbers in the file): the templates hide the sites; what separates them is each site's *excess* over its template. On the primary point, within-set accuracy is near chance for sites with little excess (codeberg 0.267, archlinux/arxiv 0.367, python/wikipedia 0.400) and high where it shows: bitbucket 0.933 (forced 1.69 % and tail 1.96 % of its cells, 67 % of its loads hit the 20 000-packet cap), ubuntu 0.833 (tail 3.49 %), github 0.833 (33 % cap hits). Timing features carry the largest importance share (0.36). The open-loop simulator could not show this: live, slower closed-loop page loads push data past the template into the tail and the forced cells.
  - **What the tunnel did** (primary, 360 visits): every load routed to its own set (1.0); forced cells 0.53 %, tail cells 0.94 %; cap hits 12.8 % of visits; mean hold 67.1 ms per held frame; max hold 510.5 ms, i.e. up to ~10 ms over the 500 ms budget when the event loop woke late.
  - **Fair time overhead** (`results/exp3/overhead_interleaved.json`, the interleaved session, mean over 12 sites): page load Mode 1 −0.0078, Mode 2 +0.5406; on-wire duration Mode 1 +0.2648, Mode 2 +2.9796.
  - **Tests:** unit (`test_morphing.py`: cells exact and lossless, delay budget, slot-by-slot equality with `morph.engine`; `test_tunnel_mode2.py`: in-process tunnel), integration 23/23 (`test_mode_switching.py`: every record 1443 / packet 1448 B in Mode 2, 0/1/2 switching during a 50 MB download), live (`test_mode2_browsing.py`: 12/12 sites to their own set).

## ADR-018 — Evaluation harness, results registry and reproducibility (P10)
- **Status:** Accepted (P10, 2026-12-14).
- **Context:** Phase 10 needs one command that regenerates every number and plot from the stored traces (FR-E1), a clean-room proof that it does, a write-up generated from JSON (FR-E3), and a results view that shows every figure (FR-UI6). Four things were in the way:
  1. Twelve `eval`/`data`/`mode2` commands wrote into `results/`, but nothing listed which file came from which command, or which files can't be regenerated offline (probes, leak check, live e2e, rehearsals, the MTU spike need the stack, a browser or the internet).
  2. `git_sha()` marked a sha dirty for any modified tracked file, so every `make eval` step after the first stamped `<sha>-dirty` on its results (the first step had rewritten a tracked result).
  3. Some outputs can't be byte-identical on a re-run: `created_at` / `git_sha` in every JSON, timing measurements (inference latency), and figures (dataset-report captions carried a timestamp; matplotlib layout differed from figures rendered in earlier phases, with identical data).
  4. The parity traces were never released, so a fresh clone couldn't rerun `eval parity`.
- **Decision:**
  1. **Results registry** `configs/results.yaml`: one group per command that writes into `results/` (id, title, kind, command, `make_eval`, `compare`, file globs, label overrides, files written elsewhere). Every JSON/PNG under `results/` must belong to exactly one group (unit test). `make_eval` groups run in their listed order.
  2. **`make eval` = `cipherpeek eval all`:** trains any model `configs/live.yaml` names but `artifacts/models/` lacks (and fails if training doesn't reproduce the ids), runs the `make_eval` groups in-process through the same CLI a user types, writes each step's runtime to `results/repro/eval_runtime.json`, rebuilds `results/index.json` and then `docs/RESULTS.md`. It fails fast and names the failing step.
  3. **`results/index.json`** lists every file with its label (from the file, else the registry; figures inherit their group's primary JSON), the primary JSON's provenance, the command that writes it and whether `make eval` does. The dashboard's results view reads it.
  4. **Generated outputs don't make a sha dirty:** `git_sha()` ignores changes under `results/` and `docs/RESULTS.md` (untracked files were already ignored). Code and config changes still mark it.
  5. **Clean room** (`cipherpeek eval clean-room`): `git clone --no-local` of the committed HEAD into a new directory, `make setup`, every release in `configs/results.yaml` → `clean_room.releases` downloaded and unpacked (sha256-verified), `make eval` from scratch (models trained, the SIMULATED sweep recomputed, no caches), then a comparison with the committed files:
     - JSON: sha256 of the canonical form (sorted keys, every `created_at` / `git_sha` key dropped). `compare: exact` groups must match; a mismatch lists the differing JSON pointers.
     - `compare: remeasured` (inference latency, the runtime record): only the inputs must match (data hash, trace count, selector); timing values are re-measured, not reproduced.
     - Files the commands write outside `results/` (`configs/mode2_points.yaml`, `configs/live.yaml`): exact bytes.
     - Figures: exact bytes, reported for information only; the criterion is on the JSON.
     The report records the source sha, whether it was pushed, the releases and archives, the clone's runtime record and every file's hashes; it stores the clone's folder name, not its absolute path.
  6. **Dataset-report figures caption the data hash, not a timestamp**, so a re-run on the same data draws the same figure.
  7. **The parity traces are released** (`data-parity-m0-home-wifi-20261214`) like the datasets, so the clean room reruns `eval parity`.
  8. **`docs/RESULTS.md` is generated** (`cipherpeek report`, Jinja template `src/cipherpeek/eval/templates/RESULTS.md.j2`). Numbers reach it only through formatting filters applied to JSON values; it carries no timestamps. Tests: every number in it appears in some results JSON at the printed precision (quoted THREAT_MODEL §8 text and the reference list are marked and skipped), the committed file equals a fresh render, and the template's own text holds no numbers. Prose states numbers, not conclusions that could go stale.
  9. **Poster notes hold no numbers** (`docs/POSTER_NOTES.md`): each message points to a RESULTS.md section and JSON pointer; a test keeps digits out.
- **Consequences:** a fresh clone with the releases reproduces the committed results with one command, and the evidence is a file (`results/repro/clean_room.json`). Live-only evidence stays cited as stored and is marked so in the index and the results view. `make eval` rewrites `results/` and `docs/RESULTS.md`; commit them together. A new results file needs a registry group, or `make test` fails.

## ADR-019 — Demo hardening: preflight, act presets, offline rungs and network calibration (P11)
- **Status:** Accepted (P11, 2026-12-14). User answers at kickoff: the demo network is only reachable at demo time; the phone hotspot is available, and every dataset was collected over it; slot ~5 minutes; display unknown.
- **Context:** the demo has to survive an unknown location: a different or missing network, a broken Docker, a first-time viewer in front of the screen. Phase 11 asks for a preflight, a fallback ladder with one command per rung, labelled replay per act, a kiosk flow and a calibration workflow with a timing-free "no calibration" option.
- **Decision:**
  1. **Preflight drives the real demo path.** `cipherpeek preflight` checks each component, then makes one demo visit per mode *through the console* (mode + attacker switched as the act buttons do, the final verdict read from the UI WebSocket by the visit's truth-bound segment). A pass therefore means the dashboard path works, not just the containers. Profiles `live` / `replay` / `host` map onto the ladder rungs. The verdict's correctness is printed but doesn't decide PASS (a Mode 2 within-set confusion is expected).
  2. **Act presets live in `configs/demo.yaml`** and are applied server-side (`POST /api/act`): live = tunnel mode + attacker; replay = the act's model, then the act's playlist. In replay the aware model's tag comes from the act, so rung C (no tunnel client) can still show the defense-aware acts. `POST /api/reset` returns to the Act 1 start and clears the dashboard.
  3. **Act playlists replay the interleaved overhead session** (P9, kind `overhead`): the same tunnel configurations, never trained on. The console reports collection kinds (`overhead`, `parity`) as the site's own kind, so the verdict panel treats them as monitored sites.
  4. **Rung B starts the built image without building** (`make up-offline`): a cached `docker compose up --build` still resolves the base image's metadata on Docker Hub, and failed offline (measured with Wi-Fi off, `scripts/ladder_offline.sh`). The image must therefore be built the night before.
  5. **The phone hotspot is the preferred uplink** (runbook rung A′ first): it is the network the models were trained on. Local Wi-Fi is the alternative.
  6. **Calibration** collects a small set per demo mode on the new network under its own env tag (same mode tags, so the collector switches the tunnel as usual). Datasets may select several envs (`home-wifi+<env>`); rounds are then qualified by env, so each network round is its own CV group. The new network's last round is held out and scored with three final models: home, home without the timing group, home + the other new rounds. Background sites are visited there too, so "new-network traffic" can't become a proxy for "a monitored site". Applying a variant is a separate, explicit command (`calibrate apply --env` / `--no-timing`), because a calibrated model is not guaranteed to be better; `calibrate fit` prints the rule-based recommendation from the measured rates.
  7. **Timing-free models are ordinary registered models**: a column-picking pipeline in front of the estimator, so the live observer feeds every model the same feature vector and needs no change. The feature groups enter the model id only when given, so every existing model id is unchanged.
- **Consequences:** `make preflight` takes about a minute live and seconds in replay. Switching models on site needs `make up` (configs are baked into the image), hence internet. The calibration rehearsal (`results/calibration/calib-rehearsal.json`) measures the collection time and data volume per mode, the input for deciding whether a calibration fits before a demo.
- **Amendment (cold-start dry run, P11, 2026-12-15):** three console changes, each found on the dashboard path in the dry run (session log):
  1. **A demo visit's truth binds at its navigation, not at its launch.** The demo visit reports a `navigating` stage right before `page.goto`. Segments between launch and navigation get `kind: after`. Bound at launch, the previous browser's stream closes (45 CLOSE frames, reaching the tunnel only as the next browser started) had taken wikipedia's truth, so its UNKNOWN was shown as wikipedia's verdict and the real, correct load was tagged `after`.
  2. **The after-load window is 10 s** (`stream.close_burst_window_s`, was 3 s). A site's leftover traffic starting 4 s after the browser closed had taken the verdict panel with an unlabelled UNKNOWN. The window may now outlast the quiet wait before the next visit, because that visit re-arms the binder at launch and binds its own page at navigation (unit test).
  3. **Source → Replay of an act's playlist switches to that act's model first**, as the act buttons do (the act with the attacker that is on, else the playlist's first act; the algorithm is kept). The Source control had replayed act1's Mode 0 traces against the Mode 1 defense-aware attacker, and every trace read UNKNOWN.
