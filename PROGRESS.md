# CipherPeek — Progress

> Single source of truth for build status. Claude Code updates it at the end of **every** session (see the CLAUDE.md session protocol).
> Legend: ⬜ not started · 🟡 in progress · ✅ done · ⛔ blocked

## Current status
- **Current phase:** 🟡 **Phase 3 — Collector + Mode 0 dataset** (started 2026-12-13).
- **Next action:** Phase 3 task 3.1 (site proposal).
- **Last updated:** 2026-12-13 (Phase 2 session)

## Phase tracker
| Phase | Title | Status | Tag | Completed |
|---|---|---|---|---|
| 0 | Bootstrap & environment | ✅ (CI run deferred) | `phase-00-done` | 2026-12-12 |
| 1 | Encrypted multiplexed tunnel (Mode 0) | ✅ | `phase-01-done` | 2026-12-13 |
| 2 | Observer capture, trace schema, segmenter, threat-model tests | ✅ | `phase-02-done` | 2026-12-13 |
| 3 | Collector + Mode 0 dataset | 🟡 | — | — |
| 4 | Features, models, Exp 1 + Exp 4 (Mode 0) | ⬜ | — | — |
| 5 | Live inference (Mode 0 vertical slice) | ⬜ | — | — |
| 6 | SOC dashboard | ⬜ | — | — |
| 7 | Shaping engine + Mode 1 + live switching + Exp 2 | ⬜ | — | — |
| 8 | Mode 2 design + offline simulator + templates | ⬜ | — | — |
| 9 | Mode 2 live + Exp 3 | ⬜ | — | — |
| 10 | Evaluation harness + results write-up | ⬜ | — | — |
| 11 | Demo hardening & delivery | ⬜ | — | — |
| S1 | Stretch: 1D-CNN (Deep Fingerprinting) | ⬜ | — | — |
| S2 | Stretch: LLM track (Exp 5, self-hosted) | ⬜ | — | — |
| S3 | Stretch: leakage estimates + multi-tab | ⬜ | — | — |

## Pending manual actions (user)
- [ ] **Fix the GitHub Actions billing hold** (`docs/SETUP.md` §3F). GitHub refuses to start CI jobs on the private repo: "recent account payments have failed or your spending limit needs to be increased". Runs 49006302349 and 49007552551 were never started. Once fixed, tell Claude "billing fixed"; Claude then re-runs CI (`gh run rerun 49007552551` or a new push), confirms it's green with `gh run watch`, and ticks the Phase 0 CI criterion in `docs/BUILD_PLAN.md`. It doesn't block Phase 3: `make lint test` (exactly what CI runs) is green locally. The unit tests open loopback sockets and spawn small Python subprocesses only, so they should run on GitHub's runners too.
- [x] **Sleep prevention for long runs** (`docs/SETUP.md` §3B): done 2026-12-13 with Raycast's Caffeinate. Verified: `caffeinate -dmi` under Raycast Backend asserts `PreventUserIdleSystemSleep` indefinitely. The AC `sleep` setting itself is still 1, which is fine while Raycast keeps caffeinate on. Long jobs also run under `caffeinate -i`.
- [ ] **At the start of Phase 3's background run (task 3.9):** charger connected and lid open. The Mac was on battery during the check. Claude checks `pmset -g batt` (AC power) and `pmset -g assertions` (Raycast caffeinate still active) before launching the run.
- [ ] **Before demo day (Phase 11):** Docker Desktop → Settings → General → "Start Docker Desktop when you sign in" (currently off).

## Handoff notes for next session
- **P3 in progress — full Mode 0 run (task 3.9) in the background** (launched 2026-12-13 ~13:55 IST; AC power + Raycast caffeinate checked with `pmset`).
  - Command: `caffeinate -i ./scripts/collect_resilient.sh --mode-tag m0 --rounds 5 --visits 6 --unmonitored-visits 2 --env home-wifi > logs/collect-m0.log 2>&1`
  - 560 slots (12 × 5 × 6 monitored + 20 × 5 × 2 unmonitored), estimated ~2.5–3 h. Log `logs/collect-m0.log`; data `data/traces/home-wifi/m0/r0N/`, `data/index.jsonl`.
  - **Resume:** re-run the same command; it skips slots that are already OK (the index is the state). Exit 2 = some slots exhausted their 3 attempts or a site was blocked: check the log, then `--retry-exhausted` or replace the site.
  - **Progress:** `grep -c "\] ok" logs/collect-m0.log`, or `uv run cipherpeek data report --mode-tag m0` (writes results/dataset/, fine to re-run).
  - Done before it: site list approved by the user (gitlab → bitbucket, nasa → isro); leak check; pilot (`pilot-m0`, 9/9 OK, `results/phase3/pilot/`).
  - Probe runs: `data/probe/phase3/20261213T072105Z/` (main, 43 × 3) and the code-spares run (5 × 3), summarised in `results/phase3/site_probe.json` / `site_probe_code_spares.json`. Re-summarise: `uv run cipherpeek collect probe --env home-wifi --summarise data/probe/phase3/<run_id>`.
  - `data/probe/phase3/20261213T071949Z/` + `data/traces/home-wifi/probe-20261213T071949Z/` are a 2-visit smoke run: ignore (the user may delete them).
- **Repo:** https://github.com/arunishrajput/cipherpeek (private), branch `main`, tags `phase-00-done`, `phase-01-done`, `phase-02-done`. Commits go directly on `main`.
- **Stack:** `make up` builds the image (cached) and starts `client`, `exit` and `observer`. It returns once all three are healthy: the tunnel is up and the observer's capture is running.
  - `make test-int` also starts the `origin` (compose profile `test`); the origin now has the network alias `cpk-marker-h7q2x9.test` (used by the hostname test).
  - The image contains the package **and `configs/`**, so after any code *or config* change, run `make up` again (it rebuilds) before integration or live tests.
  - The observer shares the client's netns: recreate it whenever `client` is recreated (`make up` does).
- **Certs:** `make certs` → `certs/exit.{crt,key,fingerprint}` (gitignored), mounted read-only as single files.
- **Observer API for the collector (P3)** (ARCHITECTURE §10; `tests/integration/stackutil.py` has working client helpers to copy):
  - **Wait for quiet.** `GET /idle` gives seconds since the last *parsed* payload packet. Wait for idle ≥ `idle_gap_s` (2.5) + margin, confirmed by a second reading one drain margin (0.25 s) later. That is `wait_observer_idle()`.
  - **Arm.** `POST /record/arm {trace_id, rel_path, timeout_s}` with `rel_path = traces/<env>/<mode_tag>/<round_id>/<trace_id>.parquet` (build it with `cipherpeek.common.tracestore.trace_path(...)`). The observer writes the next **kept** segment that **starts after arming**.
  - **Poll.** `GET /record/{trace_id}` until `done|timeout|error`. The answer carries `n_packets`, `bytes_out/in`, `duration_s`, `cap_hit`, `end_reason`, `started_at` (observer clock), `segmenter_version` (now `1-9fc426e9`) and `skipped_short`.
  - **Rules.** One recording at a time, trace ids single-use, files never overwritten (409).
  - **Clocks.** The observer and host clocks agreed within ~0.4 ms during the probe (`/status` → `now`).
- **P3 inputs from the segmentation probe** (ADR-004 notes):
  - **Dwell.** `dwell_s` > main-trace end after load (≤ 5.25 s seen) + `idle_gap_s`, so the browser close never joins the trace (it adds 2–24 packets).
  - **Quality rule.** Consider a `cut_before_load` rule (the segment ended before the page's load event).
  - **Start before navigation.** The browser launch sends 2–4 packets 0.01–0.06 s *before* `goto()`. The rule "segment started before navigation" must compare against the browser launch time, or allow that tolerance.
  - **Possible browser noise.** A 7-packet burst ~4.8 s after navigation showed up on wikipedia, python and rust-lang. It is probably browser background traffic, and the P3 leak check should identify it. It is excluded from traces at 2.5 s, but would merge at ≥ 4 s.
  - **Not yet in the launcher.** The probe used the DATASET §3 *flags* only; the prefs (Safe Browsing off, network prediction off) are P3's launcher work.
- **Re-running the Phase 2 evidence:**
  - `uv run python scripts/segmentation_probe.py` (~8 min, needs internet; restarts the observer so its lag max covers the run). Raw data goes to `data/probe/phase2/<run_id>/`, and `--analyze <dir>` redoes only the analysis. The P2 run is `20261213T060432Z`; `20261213T055752Z` is a 2-visit smoke run, ignore it.
  - `uv run python scripts/capture_latency.py` (~1 min, test stack).
- **Tests:**
  - unit + static threat-model (`make test`): 188;
  - integration (`make test-int`): 16 = P1's 10 + `test_observer.py` (2) + `tests/threat_model/test_capture_filter.py` (3) + `test_hostname_never_observed.py` (1);
  - live: 1 (`browser_smoke`).
  - Threat-model integration tests live in `tests/threat_model/` with `pytestmark = integration`; their conftest reuses `tests/integration/stackutil.py`.
- **Toolchain:** unchanged. No new dependencies (`websockets` sync client, `hypothesis` and `pyarrow` were already locked).
- Earlier planning decisions still stand: single-Mac topology (ADR-002), Claude proposes sites in P3 for the user to approve, LLM track = stretch S2 self-hosted.

## Measured results
- **P2 segmentation probe** (`results/phase2/segmentation_probe.json`, label LIVE, run `20261213T060432Z`, analysis git `f939a45`). 5 sites × 3 rounds, 15/15 visits loaded, Chromium 160.0.8195.19, live segmenter during the run `1-b294fe4e` (2.0 s). These are environment/segmentation measurements, not attack metrics:
  - Gaps before the load event: n 16 830, p99 0.0295 s, max 1.676 s. Per-visit max gap before load: p50 0.133 s, max 1.676 s.
  - Load event after navigation: p50 1.07 s, max 4.57 s. Last packet after the load event (10 s dwell): p50 4.92 s, max 9.38 s.
  - Close burst: 2–24 packets (p50 12). Stragglers > 1 s after close: 0.
  - Zero-payload segments: 3645 vs 18 304 payload segments (16.6 % of all), 2994 outgoing / 651 incoming.
  - Sweep at the chosen 2.5 s / 30 s: 14 one-trace, 1 with an extra kept post-load segment, 0 missing, 0 cap hits, 0 close included; main-trace share of packets p50 0.993, min 0.954.
  - Health: capture queue drops 0, WS drops 0, pipeline lag max 0.0115 s.
- **P2 capture latency** (`results/phase2/capture_latency.json`, label LIVE, git `2c77375`). Capture-to-parse lag per packet:
  - Spaced small requests: dumpcap p50 0.149 s / max 0.2125 s; tcpdump p50 0.0004 s / max 0.0015 s.
  - 10 MB bulk download: dumpcap max 0.2551 s; tcpdump p99 0.0303 s / max 0.0312 s.
- **P1:** no new `results/` outputs. Phase 1 has no harness or metric outputs; its evidence is pass/fail tests. The frame→record wire check (`tests/integration/test_frame_record.py`) asserts exact protocol arithmetic; the observed segment sizes are in ADR-001's evidence. Load times and transfer durations logged by tests are debug output, not results.
- **P0 MTU/offload spike** (`results/spike/mtu_offload.json`, verdict **PASS**). These are environment-feasibility numbers, not CipherPeek metrics:
  - Offloads default: max frame.len 65226, max tcp.len 65160 in the data direction (sender and receiver side). Fails the pass condition, as expected.
  - Offloads off (`tso gso gro off` on both containers): max frame.len 1514, max tcp.len 1448 in both directions; tshark dropped 0 packets. iperf3 throughput 9.12 Gbit/s (b→a) and 9.04 Gbit/s (a→b), versus 82.39 / 80.25 Gbit/s with default offloads.

## Known issues / tech debt
- **Extra kept segments after a load (P5).** A site with irregular post-load activity can produce a second kept segment after the main trace (1 of 15 probe visits: github r3, 59 packets). Armed recording records only the first, so training data is unaffected. The live pipeline (P5) must decide whether to predict on such follow-ups, e.g. by a minimum size or a cool-down.
- **`/idle` lags the wire by the pipeline delay** (< 2 ms when quiet, more under bulk load). Callers needing real silence take two readings (see handoff). `pipeline_lag_s.max` in `/status` is cumulative since the observer started.
- **The observer depends on the client's netns.** If `client` is recreated without the observer, the observer loses its interfaces. `make up` recreates both; Compose `restart: on-failure` only covers a dying capture.
- **`logs/` files can read as empty from a sandboxed shell** while a background job still holds them open; the job's real outputs are in `results/`.
- **CI never ran** because of the GitHub billing hold (see Pending manual actions). The workflow file is untested on GitHub's runners, so the first real run may surface runner-specific issues (e.g. uv cache, `make` on ubuntu-latest).
- **The spike script wasn't re-run in P1.** `scripts/spike_mtu.sh` now builds the base image from the repo root (required by the P1 Dockerfile). Its logic is unchanged, but it hasn't been re-run since; the P0 result in `results/spike/` stands.
- **Image size.** `docker image ls` reports ~3 GB; the venv is ~1 GB, and the reported figure counts compressed + unpacked layers. Fine on this machine. If it ever matters, split the ML deps into an extra.
- **Lingering half-closed streams.** A stream can stay "active" at the exit after the browser closes, until the site closes its side. This is standard TCP-proxy semantics and costs one idle socket per stream. In the P2 probe, no packet arrived later than 1 s after the browser closed (0 stragglers in 15 visits), so it hasn't affected segmentation.
- `shellcheck` isn't installed, so shell scripts were only syntax-checked (`bash -n`). Optional: `brew install shellcheck`.
- The spike takes about 3–4 minutes, mostly tshark draining a ~4 M-packet backlog at full iperf3 rate. That's fine for a one-off check.

## Session log
### 2026-12-12 — Planning session (no phase)
- Read the brief, checked the machine's toolchain, and got answers to 4 setup questions from the user (topology, sites, LLM track, repo visibility).
- Verified the two citations the brief flagged.
- Wrote: CLAUDE.md, PROGRESS.md, README.md, .gitignore, docs/{PRD, ARCHITECTURE, THREAT_MODEL, BUILD_PLAN, EXPERIMENTS, DATASET, DECISIONS, RESEARCH, SETUP, DEMO_RUNBOOK}.md.
- No code was written and no git repo existed yet (both are Phase 0 work).

### 2026-12-12 — Phase 0: Bootstrap & environment (✅, CI run deferred)
- User confirmed the private repo `cipherpeek` and the `.claude/settings.json` allowlist. Docker Desktop was already running with enough resources, so manual step A needed no action.
- Built: git repo + private GitHub repo; `scripts/doctor.sh` + `make doctor`; uv/3.12 project (`pyproject.toml`, `uv.lock`, ruff + pytest config); package skeleton with 9 documented subpackages + typer CLI; Makefile; CI workflow; `scripts/smoke_browser.py`; `deploy/docker/base.Dockerfile`; `deploy/spike/compose.yaml`; `scripts/spike_mtu.sh` + `scripts/spike_mtu_report.py`; `.claude/settings.json`.
- Evidence:
  - `gh repo view` → `cipherpeek PRIVATE`, main pushed
  - `make doctor` → all 11 checks PASS
  - `make lint test` → ruff clean, 11 passed
  - `smoke_browser.py` → "Example Domain", Chromium 160.0.8195.19
  - spike → verdict PASS (`results/spike/mtu_offload.json`)
  - no forbidden files tracked
- First spike run: the CSV was truncated because tshark was still draining its backlog. Fixed by waiting for tshark's final summary line and re-ran; the captured count now equals the CSV rows and 0 drops are reported.
- Deviation: the first green CI run is **deferred** (user decision) because GitHub Actions is blocked by an account billing hold. Recorded as a pending manual action; SETUP.md §3F has the fix steps.
- Docs updated: SETUP.md (verified versions, surprises, §3F), DECISIONS.md (ADR-002 evidence, ADR-003 → Accepted with evidence + P2 notes), CLAUDE.md command table, BUILD_PLAN checkboxes.

### 2026-12-12 → 13 — Phase 1: Encrypted multiplexed tunnel, Mode 0 (✅)
- **Decisions:**
  - Flow control is per-stream credit `WINDOW` frames, not read-pausing, so one stalled browser socket can't stall the shared connection (ARCHITECTURE §5.1).
  - The client trusts only the pinned exit cert and also checks its fingerprint; no SNI is sent; the exit sends no session tickets.
  - The image skips xgboost's unused GPU `nvidia-nccl-cu13`.
  - The live smoke swaps gnu.org (HTTP 429 to a headless visit) for debian.org.
- **Built:**
  - `tunnel/framing.py` (codec + incremental decoder) and `tunnel/config.py` + `configs/tunnel.yaml` (strict schema, no code defaults);
  - `tunnel/certs.py` + `make certs`;
  - `tunnel/session.py` (mux, credit flow control, half-close/abort, counters), `tunnel/exit.py`, `tunnel/socks5.py` + `tunnel/client.py` (one tunnel, reconnect with backoff);
  - `tunnel/control_api.py` (client :7001, exit :7003) and `common/serve.py` (uvicorn embedded in the tunnel's event loop, clean SIGTERM);
  - the `cipherpeek tunnel client|exit|gen-certs` CLI;
  - the base image from the repo root + allowlist `.dockerignore`, `deploy/compose.yaml`, `scripts/net/{disable_offloads,entrypoint}.sh`, and `make up/down/logs/ps/rebuild`;
  - the test origin (`tests/integration/origin/server.py`) and the integration + live tests.
- **Evidence (final verification from a fresh `make down`):**
  - `make lint test` → ruff clean, 101 passed.
  - `make certs && make up` → `make ps` shows client + exit `(healthy)`. Both logs show `disable_offloads: eth1 (10.77.0.0/24): tso, gso, gro off`.
  - `curl … --socks5-hostname 127.0.0.1:1080 https://example.com` → `200`.
  - `/status` counters before/after one curl of wikipedia.org: `down_real` 4918 → 134333, `up_real` 658 → 1343 (wire == real).
  - `make test-int` → 10 passed. This includes the frame→record check: in both directions, payloads 1/100/517/1000/1416 B appeared as single segments of 33/132/549/1032/1448 B, each holding exactly one record, and 1417 B split 1448 + 1.
  - `uv run pytest -m live -k browser_smoke` → 1 passed (10/10 pages fired the load event and returned HTTP 200, with no net::ERR_*, no reconnect and growing counters).
  - Client/exit logs contain 0 visited hostnames at INFO.
  - No forbidden files are tracked.
- **Stability:** the unit loopback suite was run 5× and the integration suite 3×, all green.
- **Docs:** ARCHITECTURE §3–§6 and §20, ADR-001 → Accepted, the CLAUDE.md command table and SETUP.md Phase 1 notes.

### 2026-12-13 — Phase 2: Observer capture, trace schema, segmenter & threat-model enforcement (✅)
- **Decisions:**
  - **Capture uses `tcpdump --immediate-mode -U | tshark`, not dumpcap** (ADR-003 P2 amendment). dumpcap 4.0's 250 ms libpcap block timeout delayed packets by as much as the segmenter's tick lag. Measured in `results/phase2/capture_latency.json`.
  - **`idle_gap_s` 2.5 s** (was the 2.0 default); 30 s / 20 000 / 50 and tick lag 0.25 s kept (ADR-004, from the probe).
  - **Pure ACKs stay dropped** (ADR-005).
  - **The segmenter version tag hashes its parameters** (`1-9fc426e9`).
  - **The observer repeats the tunnel addresses** in `configs/observer.yaml` (it may not import `tunnel`); a unit test keeps the two files in sync.
  - **The observer container is read-only** except `data/`.
- **Built:**
  - `common/schema.py` (PacketEvent, TRACE_DTYPE) and `common/tracestore.py` (strict 3-column Parquet, atomic writes, path builder/validator);
  - `capture/` (config, iface-by-subnet, LineParser, TsharkSource with a bounded queue, IPv4 redaction);
  - `observer/` (segmenter, recorder, broadcaster, service, API on :7002, `serve`/`tail` CLI);
  - the `observer` compose service; `make dirs`;
  - threat-model tests (`test_schema`, `test_import_boundaries`, `test_capture_filter`, `test_hostname_never_observed`) and `tests/integration/test_observer.py`;
  - `scripts/segmentation_probe.py` and `scripts/capture_latency.py`.
- **Evidence (final verification from a fresh `make down && make up`):**
  - `make lint test` → ruff clean, 188 passed. This includes the batch == stream hypothesis property; a mutation check confirmed it kills a premature-cutoff mutant. The import-boundary scan catches 5/5 injected violations.
  - `make up` → client, exit, observer `(healthy)`. `/status` → `capturing: true`, `iface: eth1`, the iface that routes 10.77.0.0/24.
  - `make test-int` → 16 passed, 3 runs in a row with the final config. This includes: observer events == an independent dumpcap capture packet for packet; SOCKS-hop/API traffic invisible; marker alias + random path + random NXDOMAIN host + tunnel IPs absent from trace files, observer logs, WS output and API answers; max length = 1448 = MSS in a 10 MB download; one Chromium load of the origin page → exactly one 3-column trace.
  - **Real-site acceptance run** (Chromium 160.0.8195.19, wikipedia, recording armed) → `done`, 90 packets, exactly 1 file in its folder. Its schema: `t: double not null`, `direction: int8 not null`, `length: int32 not null`. The demo trace was deleted afterwards.
  - `uv run pytest -m live -k browser_smoke` → 1 passed with the observer running.
  - No forbidden files are tracked.
- **Found along the way:**
  - The P1 reference capture (full snaplen, 2 MB buffer) dropped packets under a 1 MB burst. The test helper now uses `-B 32` and an optional snaplen and reports dumpcap's drop count; the comparison asserts 0 drops.
  - `/idle` can lag by the pipeline delay, so `wait_observer_idle` now confirms silence with a second reading.
- **Docs:** ARCHITECTURE §7–§10 final (+ §2, §16–§18 wording), ADR-003/004/005 → Accepted with evidence, THREAT_MODEL §3/§5/§6, DATASET §2, SETUP Phase 2 notes, the CLAUDE.md command table and BUILD_PLAN (2.2 amendment note, all boxes ticked).
