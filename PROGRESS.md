# CipherPeek — Progress

> Single source of truth for build status. Claude Code updates it at the end of **every** session (see the CLAUDE.md session protocol).
> Legend: ⬜ not started · 🟡 in progress · ✅ done · ⛔ blocked

## Current status
- **Current phase:** 🟡 Phase 2 — Observer capture, trace schema, segmenter, threat-model tests (started 2026-12-13).
- **Next action:** continue Phase 2 from its first unchecked task in `docs/BUILD_PLAN.md`.
- **Last updated:** 2026-12-13 (Phase 2 session)

## Phase tracker
| Phase | Title | Status | Tag | Completed |
|---|---|---|---|---|
| 0 | Bootstrap & environment | ✅ (CI run deferred) | `phase-00-done` | 2026-12-12 |
| 1 | Encrypted multiplexed tunnel (Mode 0) | ✅ | `phase-01-done` | 2026-12-13 |
| 2 | Observer capture, trace schema, segmenter, threat-model tests | 🟡 | — | — |
| 3 | Collector + Mode 0 dataset | ⬜ | — | — |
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
- [ ] **Fix the GitHub Actions billing hold** (`docs/SETUP.md` §3F). GitHub refuses to start CI jobs on the private repo: "recent account payments have failed or your spending limit needs to be increased". Runs 49006302349 and 49007552551 were never started. Once fixed, tell Claude "billing fixed"; Claude then re-runs CI (`gh run rerun 49007552551` or a new push), confirms it's green with `gh run watch`, and ticks the Phase 0 CI criterion in `docs/BUILD_PLAN.md`. It doesn't block Phase 2: `make lint test` (exactly what CI runs) is green locally. The Phase 1 unit tests open loopback sockets only, so they should run on GitHub's runners too.
- [ ] **Before Phase 3:** power settings for long runs (`docs/SETUP.md` §3B). Not needed yet.
- [ ] **Before demo day (Phase 11):** Docker Desktop → Settings → General → "Start Docker Desktop when you sign in" (currently off).

## Handoff notes for next session
- **P2 in-flight job (2026-12-13): segmentation probe (task 2.10).** Command:
  `caffeinate -i uv run python scripts/segmentation_probe.py > logs/phase2_probe.log 2>&1` (needs `make up` + internet, ~8 min, 15 visits).
  Output: `results/phase2/segmentation_probe.json`; raw data `data/probe/phase2/<run_id>/`. Resume: it isn't incremental, so just rerun the command; to redo only the analysis: `uv run python scripts/segmentation_probe.py --analyze data/probe/phase2/<run_id>`. (`data/probe/phase2/20261213T055752Z` is a 2-visit smoke run; ignore it.)
- **Repo:** https://github.com/arunishrajput/cipherpeek (private), branch `main`, tags `phase-00-done`, `phase-01-done`. Commits go directly on `main`.
- **Stack:** `make up` builds the image (cached, ~2.5 min the first time) and starts `client` + `exit`. It returns once the tunnel is up: the client is healthy only after `/health` returns 200.
  - `make test-int` also starts the `origin` (compose profile `test`).
  - The image contains the package, so after any code change, run `make up` again (it rebuilds) before integration or live tests.
  - The integration suite restarts the `exit` container on purpose; the client reconnects.
- **Certs:** `make certs` → `certs/exit.{crt,key,fingerprint}` (gitignored). These are mounted read-only as single files; the client gets only the crt + fingerprint.
- **For Phase 2 (observer):**
  - **Capture recipe.** Proven inside the client netns with no capture file written: `dumpcap -q -i <iface> -f 'tcp port 8443' -w - | tshark -r - -l -n -T fields …`. The tunnelnet iface in the client container is `eth1`, but find it by subnet: `ip -4 route show to exact 10.77.0.0/24`. A working test-only version is `capture_tunnel()` in `tests/integration/stackutil.py`; reuse or replace it.
  - **Observer container.** It will use `network_mode: service:client`. Port `7002` is already published on the `client` service in `deploy/compose.yaml`.
  - **What the link carries besides page data:**
    - the tunnel's TLS handshake on (re)connect;
    - `OPEN` frames (one per browser connection, and small, e.g. 40 B segments for short hostnames);
    - `WINDOW` credit frames (36 B segments, one per 256 KiB delivered per stream);
    - FIN frames (32 B);
    - pure ACKs (tcp.len 0);
    - TCP keepalive probes (zero payload, after 15 s idle).
  - **Late frames after a page load.** Streams whose site ignores a browser's half-close stay open until the site closes, so a small DATA+FIN can appear well after a page load (normal TCP-proxy behaviour). The segmenter should be robust to such stragglers.
  - **Packet sizes are exact.** A frame of F bytes is one TLS record of F + 17 and F + 22 B of TCP payload. Mode 0 uses frames up to 16 384 B, which TCP splits into 1448 B segments.
- **Tests:**
  - unit: 101, incl. the in-process loopback tunnel, scripted-peer session tests, and compose ↔ config agreement;
  - integration: 10 (`make test-int`);
  - live: 1 (`uv run pytest -m live -k browser_smoke`; needs `make up` + internet). The live smoke visits 10 public landing pages once each.
- **Toolchain:** unchanged from P0 (see `docs/SETUP.md` §1). New deps: `cryptography` 51.0.1 (runtime), `socksio` 1.0.0 (dev).
- Earlier planning decisions still stand: single-Mac topology (ADR-002), Claude proposes sites in P3 for the user to approve, LLM track = stretch S2 self-hosted.

## Measured results
- **P1:** no new `results/` outputs. Phase 1 has no harness or metric outputs; its evidence is pass/fail tests. The frame→record wire check (`tests/integration/test_frame_record.py`) asserts exact protocol arithmetic; the observed segment sizes are in ADR-001's evidence. Load times and transfer durations logged by tests are debug output, not results.
- **P0 MTU/offload spike** (`results/spike/mtu_offload.json`, verdict **PASS**). These are environment-feasibility numbers, not CipherPeek metrics:
  - Offloads default: max frame.len 65226, max tcp.len 65160 in the data direction (sender and receiver side). Fails the pass condition, as expected.
  - Offloads off (`tso gso gro off` on both containers): max frame.len 1514, max tcp.len 1448 in both directions; tshark dropped 0 packets. iperf3 throughput 9.12 Gbit/s (b→a) and 9.04 Gbit/s (a→b), versus 82.39 / 80.25 Gbit/s with default offloads.

## Known issues / tech debt
- **CI never ran** because of the GitHub billing hold (see Pending manual actions). The workflow file is untested on GitHub's runners, so the first real run may surface runner-specific issues (e.g. uv cache, `make` on ubuntu-latest).
- **The spike script wasn't re-run in P1.** `scripts/spike_mtu.sh` now builds the base image from the repo root (required by the P1 Dockerfile). Its logic is unchanged, but it hasn't been re-run since; the P0 result in `results/spike/` stands.
- **Image size.** `docker image ls` reports ~3 GB; the venv is ~1 GB, and the reported figure counts compressed + unpacked layers. Fine on this machine. If it ever matters, split the ML deps into an extra.
- **Lingering half-closed streams.** A stream can stay "active" at the exit after the browser closes, until the site closes its side. This is standard TCP-proxy semantics and costs one idle socket per stream. See the Phase 2 note in the handoff.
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

