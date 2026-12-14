# CipherPeek — Build Plan

> **One phase = one Claude Code session.** The user starts each session with `/clear` and then "Start the next phase". Claude follows the session protocol in `CLAUDE.md`.
> Each phase section is self-contained, so read **only** the phase you are on (`grep -n '^## Phase' docs/BUILD_PLAN.md`).
> Phases are ordered by dependency, not by calendar. Tick `[x]` as tasks complete. Never invent numbers: acceptance criteria check that outputs *exist and are reproducible*, not that they hit a value.

## Overview

| # | Phase | Ends with | Depends on |
|---|---|---|---|
| 0 | Bootstrap & environment | repo on GitHub, toolchain, **MTU/offload spike passed** | — |
| 1 | Encrypted multiplexed tunnel (Mode 0) | Chromium browses real sites through the tunnel | 0 |
| 2 | Observer capture, schema, segmenter, threat-model tests | segmented 3-column traces; threat-model tests green | 1 |
| 3 | Collector + Mode 0 dataset | ≥30 clean traces/site × 12 + unmonitored, backed up | 2 |
| 4 | Features, models, Exp 1 + Exp 4 (Mode 0) | registered models, exp1/exp4 JSON+PNG | 3 |
| 5 | Live inference (Mode 0 vertical slice) | live top-3/unknown < 100 ms target, replay, hot-swap | 4 |
| 6 | SOC dashboard | Act 1 runs from the dashboard | 5 |
| 7 | Shaping engine + Mode 1 + live switching + Exp 2 | Act 2 runs live | 6 |
| 8 | Mode 2 design + offline simulator + templates | ADR-007, SIMULATED Pareto, chosen operating points | 7 |
| 9 | Mode 2 live + Exp 3 | Act 3 runs live | 8 |
| 10 | Evaluation harness + results write-up | `make eval` reproduces all; RESULTS.md generated | 9 |
| 11 | Demo hardening & delivery | preflight, fallbacks, calibration, final README/runbook, dry run | 10 |
| S1 | Stretch: 1D-CNN (Deep Fingerprinting) | CNN in harness | 10 |
| S2 | Stretch: LLM track (Exp 5, self-hosted) | topic AUPRC per mode, TTFT overhead | 10 |
| S3 | Stretch: leakage estimates + multi-tab | extra eval outputs | 10 |

Stretch phases start only after Phase 11 is ✅, unless the user explicitly reorders them.

## Global Definition of Done (applies to every phase)
- Every task box in the phase is ticked, or explicitly deferred with a reason in PROGRESS.md.
- `make lint test` is green. Phases that touch the stack also need `make test-int` green, and phases that touch real browsing need the relevant `make test-live` checks green.
- Each acceptance criterion has been verified with evidence, which is summarised in the PROGRESS.md session log.
- Docs touched by the phase are updated (ARCHITECTURE, DECISIONS, DATASET, SETUP, CLAUDE.md command table).
- PROGRESS.md is updated, committed and pushed, and the tag `phase-NN-done` is pushed.
- Nothing forbidden is committed: no `data/`, `artifacts/`, `certs/`, pcaps, net-logs or secrets.

## Traceability

**Brief §11 deliverables → phases:** working tunnel (P1, P7, P9) · collector + dataset (P3, P7, P9) · shared feature extractor + threat-model test (P2, P4) · models baseline + defense-aware per mode (P4, P7, P9) · live inference + dashboard (P5, P6) · one-command eval harness (P10) · README (P11) · preflight + replay (P5, P11) · write-up (P10).

**Brief §6 pitfalls → where they are handled:**
| Pitfall | Handled by |
|---|---|
| 1 Loopback MTU / coalescing / offloads | P0 spike · P1 NODELAY + offload script + frame→record check · P2 max-length test |
| 2 Browser background noise | P3 flags/prefs + fresh profile + idle wait · P3 leak check |
| 3 QUIC bypass | P1 SOCKS rejects UDP · P3 `--disable-quic` + net-log leak check |
| 4 Segmentation mismatch | P2 one streaming segmenter + batch==stream property test · P3 armed recording |
| 5 Network drift | P4 timing-ablation · P11 venue calibration |
| 6 Site drift | P3 rounds tagged by date/env, re-collection supported · P11 recalibration |
| 7 Overfitting via splits | P4 leave-one-round-out + assertion tests |
| 8 Honest numbers | CLAUDE.md rule 2 · UI "—" (P6) · generated RESULTS.md (P10) |
| 9 Demo resilience | P5 replay · P11 preflight + fallback ladder + host-only replay |

---

## Phase 0 — Bootstrap & environment

**Goal:** a versioned private GitHub repo; a working Python/Node/Docker toolchain; and **proof that this Mac can capture realistic (≤ 1514-byte) frames on a Docker bridge**. That last item is the assumption everything else rests on. No CipherPeek features yet.

**Prerequisites:** none. (Git is not initialised yet: the planning docs and the brief sit uncommitted in the project root.)

**Read first:** `docs/SETUP.md` (all) · `ARCHITECTURE.md` §2, §17, §18 · `DECISIONS.md` ADR-002, ADR-003.

**Ask the user (at kickoff):**
1. Confirm the repo name `cipherpeek` and **private** visibility (decided 2026-12-12).
2. Do they want a project `.claude/settings.json` allowlist so long sessions need fewer approval prompts? Show the exact list from task 0.9 before writing it.

### Tasks
- [x] **0.1 Git + GitHub.** `git init -b main`. Check that `.gitignore` exists, then add `.gitattributes` (`* text=auto eol=lf`; `*.parquet *.png *.joblib binary`). First commit: `docs: planning documents and project brief`. Then `gh repo create cipherpeek --private --source . --remote origin --push` and verify with `gh repo view --json name,visibility,url`.
- [x] **0.2 Doctor script.** Write `scripts/doctor.sh`, which prints a PASS/FAIL table for: git, gh auth, uv, Python 3.12 available via uv, Docker daemon running, `docker compose version` (v2), Docker Desktop CPUs/memory (`docker info`), tshark, node/npm, free disk ≥ 20 GB. Exit non-zero on any FAIL. Add the Make target `make doctor`.
- [x] **0.3 Python project.** `uv python install 3.12`; `.python-version` = `3.12`. `pyproject.toml` (src layout, package `cipherpeek`, console script `cipherpeek = "cipherpeek.cli:app"`) with dependencies:
  - runtime: fastapi, uvicorn[standard], websockets, httpx, pydantic, pyyaml, typer, numpy, pandas, pyarrow, scikit-learn, xgboost, joblib, matplotlib, playwright;
  - dev group: pytest, pytest-asyncio, hypothesis, ruff.

  Run `uv sync` to produce `uv.lock`. Ruff config: line length 100, rules `E,F,I,B,UP,SIM`. Pytest config: markers `unit`, `threat_model`, `integration`, `live`; default `-m "not integration and not live"`; asyncio mode auto.
- [x] **0.4 Package skeleton.** Create `src/cipherpeek/{__init__.py, cli.py}` and subpackages `common, tunnel, capture, observer, collector, features, models, eval, console`. Each `__init__.py` gets a docstring stating its responsibility and import rules (ARCHITECTURE §17). `cli.py` is a typer app with `version`. Add `tests/unit/test_smoke.py`, which imports every subpackage and runs `cipherpeek version`. Create the `configs/`, `scripts/`, `deploy/`, `results/` and `tests/{unit,threat_model,integration,live}/` folders (with `.gitkeep` where they would otherwise be empty).
- [x] **0.5 Makefile.** Targets: `setup` (uv sync + `uv run playwright install chromium`), `lint`, `fmt`, `test`, `test-int`, `test-live`, `doctor`, `clean`. Each gets a one-line `##` help comment, plus a `help` target.
- [x] **0.6 CI.** `.github/workflows/ci.yml` on push and PR: checkout, install uv, `uv sync`, `make lint test`. Unit tests only, no Docker. Confirm the first run is green with `gh run list` / `gh run watch`.
- [x] **0.7 Browser smoke.** `make setup`, then `scripts/smoke_browser.py` launches the Playwright-bundled Chromium (direct, no proxy), loads `https://example.com`, and prints the title and Chromium version. Record the Chromium version in `SETUP.md`.
- [x] **0.8 Docker + MTU/offload feasibility spike** (needs manual step A).
  - Write `deploy/docker/base.Dockerfile`: `python:3.12-slim-bookworm` + `tshark tcpdump ethtool iproute2 iperf3 curl ca-certificates`, with `DEBIAN_FRONTEND=noninteractive` and tshark's non-root-capture prompt preseeded. Build it as `cipherpeek/base:dev` (arm64).
  - Write `deploy/spike/compose.yaml`: services `a` and `b` from the base image, on an internal network `spikenet` with `driver_opts: com.docker.network.driver.mtu: "1500"`, with `cap_add: [NET_ADMIN, NET_RAW]`.
  - Write `scripts/spike_mtu.sh`. It runs `iperf3` b→a and a→b (5 s each) while `tshark` on `a`'s interface records `frame.len` and `tcp.len`, twice: (1) offloads at their defaults; (2) after `ethtool -K <if> tso off gso off gro off` on **both** containers. It writes `results/spike/mtu_offload.json` (iface MTU, kernel, ethtool state, per-direction max/p50/p99 frame.len and tcp.len, packet counts, for each condition) and a short `results/spike/README.md`.
  - **Pass condition:** with offloads off, max `frame.len` ≤ 1514 and max `tcp.len` ≤ 1448 in both directions.
  - **If it fails:** try also disabling `sg`, `tx-checksumming` and `rx-gro-hw`, and try capturing on the sender side. If it still fails, mark the phase ⛔, explain the situation to the user, and follow `SETUP.md` §6 (UTM VM fallback). That requires re-planning ADR-002 with the user before continuing.
  - Tear down the spike (`docker compose -f deploy/spike/compose.yaml down`).
- [x] **0.9 (Only if the user agreed) `.claude/settings.json` allowlist.** Allow: `uv run *`, `uv sync`, `make *` (except `clean`), `docker compose *` (ps/logs/up/down/build/exec), `docker info`, `docker build *`, `git status|diff|log|add|commit|tag|push` (no `--force`), `gh run *`, `gh repo view`, `gh release *`, `pytest`, `tshark -r *`. Never allow `rm -rf`, `git push --force` or `git reset --hard`.
- [x] **0.10 Docs.** Update `SETUP.md` with the exact verified versions and steps (and any surprises), ADR-003 with the spike evidence (Accepted or Rejected), and the CLAUDE.md command table. Update PROGRESS.md.

### 👤 Manual steps (Claude gives these at kickoff; details in `SETUP.md` §3)
- **A. Start Docker Desktop and give it resources:** open Docker Desktop; Settings → Resources → CPUs ≥ 6, Memory ≥ 8 GB, Disk ≥ 64 GB → Apply & restart; wait for "Engine running". Then confirm in chat.
- **B. Power settings for later long runs:** System Settings → Battery → Options → turn on "Prevent automatic sleeping on power adapter when the display is off", and keep the charger connected during collection phases.

### Acceptance criteria
- [x] `gh repo view --json name,visibility` → `cipherpeek`, `PRIVATE`; `main` pushed.
- [x] `make doctor` → all PASS.
- [ ] `make lint test` green locally; the first CI run on GitHub is green. _Local: green. CI: **deferred** (user decision, 2026-12-12). GitHub refused to start the job because of an account billing hold; see PROGRESS.md "Pending manual actions" and SETUP.md §3F._
- [x] `uv run python scripts/smoke_browser.py` prints the title "Example Domain" and a Chromium version.
- [x] `results/spike/mtu_offload.json` exists, and its offloads-off condition meets the pass condition in both directions. ADR-003 is updated with that file path.
- [x] Tag `phase-00-done` is on origin.

### Outputs
Repo on GitHub · `pyproject.toml`, `uv.lock`, `Makefile`, `scripts/doctor.sh`, `scripts/smoke_browser.py`, `scripts/spike_mtu.sh`, `deploy/docker/base.Dockerfile`, `deploy/spike/compose.yaml`, `.github/workflows/ci.yml`, `results/spike/*`.

### Risks & notes
- tshark inside the container may need the `wireshark-common/install-setuid` debconf preseed. We run as root in the container, so capture works with NET_RAW.
- If xgboost or pyarrow wheels fail on Python 3.12 arm64 (unlikely), pin earlier versions and record it in SETUP.md.

**Wrap-up:** commit `chore(progress): complete phase 0 — bootstrap & environment`; tag `phase-00-done`; push with tags.

---

## Phase 1 — Encrypted multiplexed tunnel (Mode 0)

**Goal:** Chromium on the Mac browses real websites through SOCKS5 → `client` container → **one TLS 1.3 connection on tunnelnet** → `exit` container → internet. Mode 0 only; there is no shaping yet.

**Prerequisites:** Phase 0 ✅ (spike passed, Docker running).

**Read first:** `ARCHITECTURE.md` §2–§6.2, §6.5, §19 · `DECISIONS.md` ADR-001, ADR-002 · `THREAT_MODEL.md` §3.

### Tasks
- [x] **1.1 Framing codec** (`cipherpeek.tunnel.framing`): frame dataclass, type/flag enums, `encode()`, an incremental `FrameDecoder.feed(bytes) -> list[Frame]`, and constants (header 10 B, `MAX_SHAPED_FRAME = 1426` computed from config MSS/MTU). Unit tests: round-trip for every type; byte-at-a-time feeding; payload_len/pad_len bounds; padding is zero-filled and stripped; malformed and oversized frames are rejected; hypothesis property tests.
- [x] **1.2 Certificates** (`cipherpeek tunnel gen-certs`, `make certs`): self-signed ECDSA P-256 exit cert/key in `certs/`, plus a SHA-256 fingerprint file. TLS contexts are TLS 1.3 only. The client verifies the pinned fingerprint after the handshake.
- [x] **1.3 Exit** (`cipherpeek.tunnel.exit`): asyncio TLS server on `:8443`. `OPEN` → resolve + connect with a timeout → `OPEN_OK`/`OPEN_ERR`. Bidirectional DATA pumps, half-close (`FIN` flag) and `CLOSE`, per-stream backpressure (decide WINDOW frames vs read-pausing and record the choice in ARCHITECTURE §5/§20), and `TCP_NODELAY`.
- [x] **1.4 Client** (`cipherpeek.tunnel.client`): SOCKS5 server on `:1080` (no auth; CONNECT; ATYP domain/IPv4/IPv6; correct error replies; BIND and UDP ASSOCIATE rejected). Stream ids are allocated here, and all streams are muxed over one persistent tunnel connection with reconnect and backoff. `TCP_NODELAY`.
- [x] **1.5 Frame→record check:** a test proving that one frame written by our writer produces exactly one TLS record, and that frames ≤ 1426 B produce one TCP segment, with no coalescing by asyncio's SSL transport. For example, capture an integration run and match packet sizes to known frame sizes. If coalescing happens, switch to `ssl.SSLObject` + `MemoryBIO` with explicit writes and record that as an ADR.
- [x] **1.6 Counters:** `up_real`, `up_wire`, `down_real`, `down_wire` and frame counts on the client; the same on the exit.
- [x] **1.7 Control & stats APIs:** client FastAPI on `:7001` (`GET /health`, `GET /status`, `GET /counters`, `PUT /mode`, where only mode 0 is accepted for now and others return 409), running in the same event loop. Exit `GET /health`, `GET /stats` on `:7003`. `configs/tunnel.yaml` holds ports, IPs and sizes.
- [x] **1.8 Compose stack** (`deploy/compose.yaml`): services `client` and `exit` (base image + package), networks `tunnelnet` (internal, MTU 1500, `10.77.0.0/24`, client `.10`, exit `.20`), `frontnet` and `egressnet`. Published ports bound to `127.0.0.1` (1080, 7001, 7002 reserved for the observer, 7003). An entrypoint runs `scripts/net/disable_offloads.sh` (finds the tunnelnet iface by subnet; NET_ADMIN). Certs mounted read-only. Healthchecks. Make targets `up`, `down`, `logs`, `ps`, `rebuild`.
- [x] **1.9 Origin test service** (compose profile `test`): an HTTPS server on egressnet with a self-signed cert, serving deterministic pages (several fixed-size files, plus a page with ~20 subresources).
- [x] **1.10 Integration tests** (`-m integration`): byte-exact downloads (sha256) of all origin files via `socks5h`; 20 parallel streams; a 50 MB transfer; a client disconnect mid-stream; an exit restart → the client reconnects and new streams work; the client opens exactly one connection to `10.77.0.20:8443` (checked with `ss -tn` in the client container).
- [x] **1.11 Live browser smoke** (`-m live`): Playwright Chromium on the host with `--proxy-server=socks5://127.0.0.1:1080`, `--host-resolver-rules="MAP * ~NOTFOUND , EXCLUDE 127.0.0.1"` and `--disable-quic`, loading ~10 popular public landing pages. Assert that the load event fires with no `net::ERR_*`. Log the load times for debugging only; they are not results.
- [x] **1.12 Docs:** ARCHITECTURE §5–§6 (final frame layout, flow control), ADR-001 → Accepted with evidence, the CLAUDE.md command table (`make up/down/logs/certs/test-int/test-live`).

### Acceptance criteria
- [x] `make test` green (framing unit + property tests).
- [x] `make certs && make up` → both services healthy (`make ps`).
- [x] `curl -s -o /dev/null -w '%{http_code}' --socks5-hostname 127.0.0.1:1080 https://example.com` → `200`.
- [x] `make test-int` green, including the frame→record check (1.5).
- [x] `uv run pytest -m live -k browser_smoke` green.
- [x] `curl 127.0.0.1:7001/status` shows growing counters after browsing.

### Risks & notes
- Head-of-line blocking on one TCP connection is inherent and acceptable; document it.
- Don't log hostnames at INFO on the client or exit. These are operator-side logs, but keep them lean.

**Wrap-up:** commit `chore(progress): complete phase 1 — encrypted multiplexed tunnel`; tag `phase-01-done`; push.

---

## Phase 2 — Observer capture, trace schema, segmenter & threat-model enforcement

**Goal:** a passive `observer` that sees only the tunnel link, converts it to `PacketEvent(t, direction, length)`, cuts page loads with **one shared streaming segmenter**, and stores 3-column traces. It comes with tests that prove the threat model.

**Prerequisites:** Phase 1 ✅.

**Read first:** `THREAT_MODEL.md` (all) · `ARCHITECTURE.md` §7–§10, §17 (import rules) · `DECISIONS.md` ADR-003, ADR-004, ADR-005.

### Tasks
- [x] **2.1 Schema** (`cipherpeek.common.schema`): frozen, slotted `PacketEvent(t: float, direction: int, length: int)`; `TRACE_COLUMNS = ("t", "direction", "length")` and dtypes.
- [x] **2.2 Capture** (`cipherpeek.capture`): `TsharkSource` spawns tshark exactly as in ARCHITECTURE §7. It auto-detects the tunnel iface by subnet, parses lines into direction (IPs dropped inside the parser) and drops zero-length segments. Output is an async iterator of `PacketEvent`, fed through a bounded queue with a drop counter. Unit tests use canned tshark output lines. *(Built: `tcpdump --immediate-mode -U … -w - | tshark -r -`, ADR-003 P2 amendment.)*
- [x] **2.3 Observer container:** an `observer` service (`network_mode: service:client`, `cap_add: [NET_RAW, NET_ADMIN]`, `./data` rw, `./artifacts` ro, port 7002 declared on `client`) running `cipherpeek observer serve`.
- [x] **2.4 Segmenter** (`cipherpeek.observer.segmenter`): a streaming state machine (`feed(event)`, `tick(now)`, `SEGMENTER_VERSION`, config from `configs/observer.yaml`) plus `segment_batch(events)`, which runs the same machine. Unit tests cover gaps, caps, `min_packets` discard and determinism. A **hypothesis property test** checks batch == stream.
- [x] **2.5 Trace store** (`cipherpeek.common.tracestore`): write/read per-trace Parquet with exactly `TRACE_COLUMNS` and `t` relative to the first packet; a path builder (`data/traces/<env>/<mode_tag>/<round>/<trace_id>.parquet`); schema validation on both read and write.
- [x] **2.6 Observer API skeleton** (`:7002`): `GET /health`, `GET /status`, `GET /idle`, `POST /record/arm`, `GET /record/{trace_id}`, and `WS /ws/events` (packet batches + segment start/end). No models yet.
- [x] **2.7 Debug CLI:** `cipherpeek observer tail` prints live events and segments from the WS.
- [x] **2.8 Threat-model tests** (`tests/threat_model/`, see `THREAT_MODEL.md` §6): `test_schema.py`, `test_import_boundaries.py` (AST scan), `test_capture_filter.py` (integration: observer event count == an independent tshark count on the tunnel 5-tuple; zero events from the SOCKS hop or other ifaces), and `test_hostname_never_observed.py` (integration: request a unique marker hostname via SOCKS through the origin service; grep trace files, observer logs and recorded WS output → not found).
- [x] **2.9 Max-length check:** an integration assertion that the max captured `length` ≤ 1448 during a bulk download (offloads really are off).
- [x] **2.10 Segmentation probe:** load ~5 real sites ×3 through Chromium while the observer records gap statistics. Write `results/phase2/segmentation_probe.json` (inter-packet gap distribution within loads, quiet-period lengths between loads, cap-hit counts). Choose `idle_gap_s`/`max_trace_s` from it, and record the reasoning and evidence path in ADR-004. Revisit ADR-005 (pure ACKs) with the same data.
- [x] **2.11 Docs:** ARCHITECTURE §7–§10 final, ADR-003/004/005 → Accepted, CLAUDE.md commands (`observer tail`).

### Acceptance criteria
- [x] `make test` green, including the static threat-model tests and the batch == stream property test.
- [x] `make up` brings up client, exit and observer, all healthy. `curl 127.0.0.1:7002/status` shows `capturing: true` on the tunnel iface.
- [x] `make test-int` green, including `test_capture_filter`, `test_hostname_never_observed` and the max-length check.
- [x] One Chromium page load through the tunnel, with recording armed, produces exactly one trace file, which has exactly 3 columns (show `pyarrow` schema output).
- [x] `results/phase2/segmentation_probe.json` exists and ADR-004 cites it.

**Wrap-up:** commit `chore(progress): complete phase 2 — observer & threat model`; tag `phase-02-done`; push.

---

## Phase 3 — Collector + Mode 0 dataset

**Goal:** automated, clean, labelled, resumable collection, and the **full Mode 0 dataset** (monitored + unmonitored) collected, reported on and backed up.

**Prerequisites:** Phase 2 ✅.

**Read first:** `DATASET.md` (all) · `ARCHITECTURE.md` §11 · `EXPERIMENTS.md` §2 · `PRD.md` FR-C*.

**Ask the user (at kickoff):**
1. Review the proposed `configs/sites.yaml` (12 monitored + ~20 unmonitored, each with a one-line reason) and approve or edit it. Probe results (task 3.2) come first so the user can approve with evidence.
2. Choose the environment tag for this network (default `home-wifi`).
3. Confirm the Mac can stay plugged in and awake for the background run (several hours).

### Tasks
- [x] **3.1 Site proposal** (`configs/sites.yaml`): `id`, `url`, `kind` (monitored|unmonitored), `group_hint` (for Mode 2 look-alikes), `notes`. Use the criteria in `DATASET.md` §12 (public, no login, stable, works from India without consent walls or captchas, no autoplay video or persistent streaming, mix of sizes, some look-alike pairs).
- [x] **3.2 Probe** (`cipherpeek collect probe`): load each candidate 3× through the tunnel and report load OK, HTTP status, final host, consent/captcha heuristics, segment duration and cap-hit rate in `results/phase3/site_probe.json`. Replace unstable sites, then get user approval.
- [x] **3.3 Shared browser launcher** (`cipherpeek.collector.browser`): fresh profile per visit; flags and prefs from `configs/collector.yaml` (`DATASET.md` §3); SOCKS5 proxy + `host-resolver-rules`; service workers blocked; fixed viewport, locale and timezone. Follow **ADR-011**: the same Chromium binary and mode for collection and demo (full Chromium via `channel="chromium"`, not the headless shell), and record the version in the index.
- [x] **3.4 Visit procedure** (`cipherpeek.collector.visit`) as in ARCHITECTURE §11: wait for observer idle → arm → launch → navigate → load event → dwell → close → fetch the segment → validate → write an index line. Page metadata kept for quality checks and TO only: HTTP status, final host match (a boolean), `page_load_ms` from Navigation Timing, and consent/captcha flags (booleans, no page content stored).
- [x] **3.5 Quality & quarantine** (`DATASET.md` §5): nav timeout, HTTP ≥ 400, captcha or consent detected, redirect off-site, `n_packets < min`, `bytes_in < min`, cap-hit policy, segment started before navigation. Up to 2 retries per slot. Quarantined traces go to `data/quarantine/` with a reason.
- [x] **3.6 Rounds & resume** (`cipherpeek collect run --mode-tag m0 --rounds 5 --visits 6 --unmonitored-visits 2 --env <env>`): round-robin slots shuffled per round (fixed seed); resumes by skipping slots that are already OK; progress log with ETA; a polite minimum gap between visits to the same site.
- [x] **3.7 Leak check** (`cipherpeek collect leakcheck`): N visits with `--log-net-log`. Assert that every connection goes to the SOCKS proxy, with no direct sockets, no host DNS and no QUIC. Output `results/phase3/leakcheck.json` (counts only, no hostnames). Delete the net-logs afterwards.
- [x] **3.8 Pilot:** 3 sites × 1 round × 3 visits. Inspect traces and the quality report, and fix what's needed.
- [x] **3.9 Full Mode 0 run (background):** `caffeinate -i` + run in the background. Monitored 12 × 5 rounds × 6 = 360 slots; unmonitored ~20 × 5 × 2 ≈ 200 slots. Record the command and log path in PROGRESS.md **before** waiting. Watch the quarantine rate and pause to fix anything systematic.
- [x] **3.10 Dataset report** (`cipherpeek data report --mode-tag m0`): `results/dataset/report_m0.json` + PNGs (OK traces per site × round, quarantine reasons, packet-count and duration distributions).
- [x] **3.11 Archive & backup** (`cipherpeek data pack --mode-tag m0`): `data/archives/cipherpeek-data-m0-<env>-<date>.tar.zst` + sha256 → `gh release create data-m0-<env>-<date> <files> --notes "<summary>"`. Document the restore steps in DATASET.md §9 and test the restore once into a temp dir.
- [ ] ~~**3.12**~~ **Skipped (not needed):** the full run took ~2 h 3 min in one lane. Original task: **3.12 (Optional, only if throughput is a real problem) parallel lanes:** N independent client/exit/observer stacks (separate tunnelnets and ports) collecting different slots at once. Record it as an ADR if done.
- [x] **3.13 Docs:** DATASET.md (final flags as actually used, the approved site list summary, collection dates), CLAUDE.md commands.

### 👤 Manual steps
- Keep the Mac on power with the lid open during the background run (or connect an external display). Don't put it to sleep.

### Acceptance criteria
- [x] The user approved `configs/sites.yaml` (noted in the PROGRESS session log).
- [x] `results/phase3/leakcheck.json` shows zero non-proxy connections.
- [x] The index shows ≥ 30 OK traces per monitored site, with ≥ 1 in **every** one of the 5 rounds per site; unmonitored traces present for every unmonitored site.
- [x] `results/dataset/report_m0.json` + PNGs exist and were generated by command.
- [x] A release asset exists (`gh release view data-m0-…`) and the restore was tested.
- [x] `make test` green (collector unit tests: slot planning, resume, quality rules).

### Risks & notes
- Sites with heavy third-party ads vary a lot between visits. Prefer stable ones, but keep some realistic variety.
- If a site starts blocking mid-run, quarantine it, report it to the user, and replace it before Phase 4. Keep its ID out of training.

**Wrap-up:** commit `chore(progress): complete phase 3 — collector & Mode 0 dataset`; tag `phase-03-done`; push.

---

## Phase 4 — Features, models, Exp 1 + Exp 4 (Mode 0)

**Goal:** the shared feature extractor, RF + XGBoost with leave-one-round-out CV, a model registry, an open-world rejection threshold, and the first two experiments regenerated by command.

**Prerequisites:** Phase 3 ✅ (Mode 0 dataset present locally; if not, restore it from the release).

**Read first:** `EXPERIMENTS.md` §1–§3, Exp 1, Exp 4 · `ARCHITECTURE.md` §12, §13, §15 · `THREAT_MODEL.md` §6.

### Tasks
- [x] **4.1 Tabular features** (`cipherpeek.features.tabular`): `extract(trace) -> np.ndarray`, `FEATURE_NAMES`, `FEATURE_VERSION`, and the feature groups from ARCHITECTURE §12 (≈60 features). `truncate(trace, n)` for early prediction. Unit tests: hand-computed tiny traces, determinism, group toggling (timing off), and invariance (e.g. scaling time changes only timing features).
- [x] **4.2 Sequence representation** (`cipherpeek.features.sequence`): length 5000, channels `direction` and `direction*length/1500` (for S1).
- [x] **4.3 Dataset loader** (`cipherpeek.models.dataset`): index filters (env, mode_tag, kind, status ok) → X, y, groups=round, meta; feature cache under `artifacts/features/<FEATURE_VERSION>/<data_hash>.parquet`.
- [x] **4.4 CV** (`cipherpeek.models.cv`): leave-one-round-out (5 folds) with an assertion that every fold's test set contains every monitored site; a site-disjoint unmonitored split for open-world (`EXPERIMENTS.md` §2.3). Tests on synthetic data prove there is no round leakage.
- [x] **4.5 Training** (`cipherpeek train`): RF and XGBoost, with a small seeded hyperparameter search using inner LORO on training rounds only (search spaces in `configs/models.yaml`). The final model is fit on all rounds. Also an **early-prefix model** trained on `truncate(trace, n_early)`. *(As built, ADR-013: the registered models are open-world; `early_n` lives in `configs/models.yaml` and the model meta, not in `configs/live.yaml`.)*
- [x] **4.6 Registry** (`cipherpeek.models.registry`): save/load with the `meta.json` fields from ARCHITECTURE §13; refuse to load on a version mismatch. Write `configs/live.yaml` with the m0 baseline entries.
- [x] **4.7 Eval framework + Exp 1** (`cipherpeek eval exp1`): `results/exp1/metrics.json` (top-1, top-3, macro-F1 per algo, per fold, mean ± std; plus the timing-ablation variant), `confusion_<algo>.png`, `feature_importance_<algo>.{png,json}`. Provenance block as in EXPERIMENTS §6.
- [x] **4.8 Exp 4 — open world** (`cipherpeek eval exp4`): monitored + `unmonitored` class; threshold sweep → PR curve, AUPRC, FPR@90%TPR (definitions in EXPERIMENTS §3.2); operating threshold chosen by the rule in EXPERIMENTS and stored in the model meta. Outputs in `results/exp4/`.
- [x] **4.9 Latency microbenchmark:** feature extraction + predict per trace (p50/p95, warm) → `results/perf/inference_latency.json`.
- [x] **4.10 Threat-model tests:** `test_feature_inputs.py`, `test_no_forbidden_in_artifacts.py`.
- [x] **4.11 Docs:** EXPERIMENTS (anything refined), ARCHITECTURE §12–§13, PROGRESS "Measured results" (copied from JSON, with paths).

### Acceptance criteria
- [x] `make test` green (features, CV-leakage and threat-model tests).
- [x] `uv run cipherpeek eval exp1` and `uv run cipherpeek eval exp4` regenerate all their outputs from stored traces, and a second run produces the same JSON (excluding timestamps).
- [x] Registry entries exist for m0 baseline RF and XGB (final + early), loadable through `configs/live.yaml`.
- [x] PROGRESS.md lists the exp1/exp4 headline numbers **copied** from JSON, with file paths.

**Wrap-up:** commit `chore(progress): complete phase 4 — features, models, exp1 & exp4`; tag `phase-04-done`; push.

---

## Phase 5 — Live inference (Mode 0 vertical slice complete)

**Goal:** browser → tunnel → capture → segment → features → prediction, **live**, with early and final predictions, an unknown state, model hot-swap, a labelled replay source, and a demo launcher.

**Prerequisites:** Phase 4 ✅.

**Read first:** `ARCHITECTURE.md` §9–§11, §13 · `DECISIONS.md` ADR-011 · `EXPERIMENTS.md` §3.5 (live metrics).

### Tasks
- [x] **5.1 Inference pipeline** in the observer: an early prediction at `n_early` packets and a final one at segment end. Top-3 + unknown rule (ARCHITECTURE §10), with `latency_ms` measured per inference and included in each WS message.
- [x] **5.2 Model hot-swap:** preload every model in `configs/live.yaml`; `POST /model`, `GET /models`; swapping takes effect for the next segment.
- [x] **5.3 Sources:** `LiveSource` (capture) and `ReplaySource` (traces chosen by index filter or playlist file; real-time or sped-up; loop), through the same pipeline. Every message carries `source: live|replay`. `POST /source`.
- [x] **5.4 Host-only replay:** `uv run cipherpeek observer serve --source replay` works with Docker stopped (fallback ladder).
- [x] **5.5 Demo launcher** (`cipherpeek demo visit <site_id|url>`): the shared browser launcher, **headed**, fresh profile. Waits for observer idle, records `page_load_ms`, and closes after the dwell.
- [x] **5.6 Headed-vs-collection parity check** (ADR-011): use the demo launcher for 12 sites × 3 visits (tagged `kind: parity`, excluded from training) and evaluate the m0 models on them → `results/phase5/parity_check.json`. If accuracy is clearly worse than the Exp 1 CV results, tell the user and decide (an ADR) whether to recollect headed or fine-tune. Don't hide it.
- [x] **5.7 Live end-to-end check:** a script visits every monitored site once via the demo launcher and records the live predictions vs ground truth and latency p50/p95 → `results/phase5/live_e2e_m0.json` (labelled LIVE, small n) and `results/perf/live_latency.json`.
- [x] **5.8 Tests:** pipeline unit tests (fake source → expected messages), replay tests, hot-swap test; integration: a live segment produces a prediction message.
- [x] **5.9 Docs:** ARCHITECTURE §10 final API, CLAUDE.md commands (`demo visit`, replay usage), ADR-011 outcome.

### Acceptance criteria
- [x] `uv run cipherpeek demo visit <monitored site>` → `cipherpeek observer tail` shows an early and a final top-3 prediction with `source: live`.
- [x] `results/perf/live_latency.json` exists (p50/p95 reported honestly against the < 100 ms target; if missed, there's a note and a fix plan).
- [x] Replay with Docker stopped streams labelled `replay` predictions.
- [x] `results/phase5/parity_check.json` and `live_e2e_m0.json` exist; any decisions are recorded.
- [x] `make test` and `make test-int` green.

**Wrap-up:** commit `chore(progress): complete phase 5 — live inference`; tag `phase-05-done`; push.

---

## Phase 6 — SOC dashboard

**Goal:** a polished, projector-readable live console. **Act 1** of the demo runs entirely from it.

**Prerequisites:** Phase 5 ✅.

**Read first:** `ARCHITECTURE.md` §14 · `PRD.md` FR-UI* · `DEMO_RUNBOOK.md` (acts) · `THREAT_MODEL.md` §1, §4 (for the observer panel copy).
**Skills:** load `frontend-design` (visual direction) before building the UI; use Playwright for screenshots.

**Ask the user (at kickoff):** show 2–3 short visual direction options (palette, typography, layout sketch) and let them pick one.

### Tasks
- [x] **6.1 Console backend** (`cipherpeek console serve`, host `:8080`): aggregates the observer WS, client `/status` and exit `/stats`; one UI WebSocket (packet batches ~20 Hz, counters ~2 Hz); REST endpoints from ARCHITECTURE §14; graceful "disconnected" states. Unit tests for the aggregation and rate limiting.
- [x] **6.2 Frontend scaffold** (`dashboard/web`, Vite + React + TS): build output goes to `dist/`, served by the console. `make web` and `make web-dev`. Fonts and assets bundled locally, no CDN.
- [x] **6.3 Panels** (ARCHITECTURE §14): waveform (canvas; rolling ~30 s; outgoing up, incoming down; segment markers) · predictions (top-3 bars, early/final badge, UNKNOWN state, latency) · "What the observer sees" (live sample rows of t/direction/length; DNS/SNI/IPs/payload/headers shown crossed out) · control strip (mode 0/1/2 with 1/2 disabled and a "coming in Phase 7/9" tooltip; attacker switch) · BO/TO gauges ("—" until data arrives) · judge site picker · results view (PNGs + key JSON values, each with its source path) · health bar · REPLAY banner.
- [x] **6.4 Visual quality:** dark SOC theme, large type, colour-blind-safe direction colours, high projector contrast, layouts for 1920×1080 and 1366×768, subtle motion only.
- [x] **6.5 Verification:** Playwright screenshots of each state (idle, live load, final prediction, unknown, replay, component disconnected) → `docs/screenshots/`. Check that no console errors appear.
- [x] **6.6 Act 1 rehearsal:** from the dashboard, the site picker launches 3 sites and their predictions appear. Note the issues found and fix them.
- [x] **6.7 Docs:** ARCHITECTURE §14 final, DEMO_RUNBOOK Act 1 steps updated with the real UI, CLAUDE.md commands.

### Acceptance criteria
- [x] `make web && uv run cipherpeek console serve` → the dashboard at `http://127.0.0.1:8080` shows all panels.
- [x] Act 1 performed end to end from the UI (evidence: screenshots + session log).
- [x] The REPLAY banner shows whenever `source=replay`. BO/TO show "—" with no data.
- [x] `make test` green (console backend tests).

**Wrap-up:** commit `chore(progress): complete phase 6 — SOC dashboard`; tag `phase-06-done`; push.

---

## Phase 7 — Shaping engine + Mode 1 + live switching + Exp 2

**Goal:** a both-ends shaping engine with live mode switching, Mode 1 naive padding, BO/TO counters wired into the gauges, a Mode 1 dataset, and Exp 2 (zero-shot vs retrained attacker). **Act 2** runs live.

**Prerequisites:** Phase 6 ✅.

**Read first:** `ARCHITECTURE.md` §6.3–§6.5 · `EXPERIMENTS.md` §3.4, Exp 2 · `DATASET.md` §8 (mode tags).

### Tasks
- [x] **7.1 Shaper** (`cipherpeek.tunnel.shaper` + `policies/`): a per-direction scheduler on both ends with a `Policy` interface. Mode 0 is refactored into `Mode0Passthrough`; prove there's no regression (integration tests, plus a capture comparison of size distributions vs pre-refactor).
- [x] **7.2 Control protocol:** `CONTROL{op:"set_mode"}` + ack with seq numbers. `PUT /mode` applies the change live. `GET /status` shows `mode_client`, `mode_exit` and `synced`.
- [x] **7.3 Mode 1 policy:** bucket padding (buckets from `configs/tunnel.yaml`) plus Poisson PAD frames at rate λ while active, in both directions. The param set gets a `config_id` hash, and the mode tag is `m1-<config_id>`.
- [x] **7.4 Counters & gauges:** padding/dummy bytes and shaping delay on both ends; exit `/stats`; live BO/TO per EXPERIMENTS §3.4 (generate `results/baselines/page_load_m0.json`, the per-site median m0 page-load time from the index, with `cipherpeek data baselines`; *as built: `cipherpeek eval baselines`, P6*); dashboard gauges wired and the mode switch enabled for 0/1.
- [x] **7.5 Tests:** unit (bucket sizes only; no data loss; PAD discarded by the receiver); integration (byte-exact downloads in Mode 1; switching 0→1→0 repeatedly **during** a 50 MB download without corruption or reconnect); live (Chromium loads every monitored site in Mode 1).
- [x] **7.6 Capture evidence:** the Mode 1 size histogram clusters at the buckets → `results/phase7/mode1_size_hist.{png,json}`.
- [x] **7.7 Mode 1 dataset:** `cipherpeek collect run --mode-tag m1-<cfg> --rounds 5 --visits 6` (monitored; unmonitored 5 × 1 optional) in the background; report; pack; release.
- [x] **7.8 Exp 2** (`cipherpeek eval exp2`): baseline m0 models zero-shot on Mode 1 vs defense-aware models trained on Mode 1 (LORO); accuracy drop and rebound; feature-importance shift m0 → m1; BO/TO of Mode 1 from traces and page-load times → `results/exp2/`.
- [x] **7.9 Register** the `m1` aware models and update `configs/live.yaml`. The dashboard attacker switch works in Mode 1.
- [x] **7.10 Act 2 rehearsal** from the dashboard, without restarting anything. Update DEMO_RUNBOOK.
- [x] **7.11 Docs:** ARCHITECTURE §6.3–§6.5 final, DATASET (m1 tags), PROGRESS measured results.

### Acceptance criteria
- [x] Live mode switch test green (integration); browsing works in Modes 0 and 1.
- [x] Mode 1 dataset meets the same per-site/per-round criteria as Phase 3, with a release asset.
- [x] `uv run cipherpeek eval exp2` regenerates `results/exp2/*`.
- [x] Act 2 rehearsed live (session-log evidence + screenshot).

**Wrap-up:** commit `chore(progress): complete phase 7 — shaping engine & Mode 1`; tag `phase-07-done`; push.

---

## Phase 8 — Mode 2 design + offline simulator + templates

**Goal:** decide the Mode 2 algorithm (ADR-007); build anonymity sets, templates and the radix trie from our own traces; build an offline simulator that respects the add-only constraint; run the **SIMULATED** privacy-vs-overhead sweep; choose operating points.

**Prerequisites:** Phase 7 ✅ (Mode 0 and Mode 1 datasets present).

**Read first:** `RESEARCH.md` (Chameleon, Lightening the Load, Walkie-Talkie/Tamaraw) · `ARCHITECTURE.md` §6.6 · `EXPERIMENTS.md` Exp 3, §4 (SIMULATED rules) · `THREAT_MODEL.md` §7.

### Tasks
- [x] **8.1 Read the papers:** Chameleon (arXiv:2608.20160): candidate selection, many-to-many mapping, radix-trie synchronisation, normalized prefix matching, trace mutation. Lightening the Load (arXiv:2509.01046): cluster-based grouping. Write **ADR-007** covering the chosen design, what we adopt vs adapt (Tor PT → HTTPS tunnel; cells → frames), the naming ("Chameleon-inspired"), and the parameters.
- [x] **8.2 Representation helpers:** trace ↔ burst sequence (direction runs with bytes and timing), and normalization for prefixes.
- [x] **8.3 Anonymity sets:** cluster the 12 monitored sites into sets of size K using Mode 0 trace distances (minimising expected padding) → `artifacts/mode2/sets_K<k>.json`. Report the set compositions.
- [x] **8.4 Templates:** per set, a pool of P templates (supersequences dominating ≥ a configurable quantile of member traces; randomized many-to-many assignment) → `artifacts/mode2/templates_<config_id>.json` with provenance (data hash, seeds).
- [x] **8.5 Radix trie** over normalized direction prefixes → candidate template ids; deterministic, given the shared seed and session nonce. Unit tests: insert, longest-prefix lookup, normalization, pruning.
- [x] **8.6 Overflow fallback:** a regularized tail (constant-size frames at a fixed rate until idle) when real data outgrows the template.
- [x] **8.7 Simulator** (`cipherpeek.eval.simulate`): applies Mode 2 (and Mode 1, for validation) to recorded Mode 0 traces. **Hypothesis property tests**: real bytes per direction are preserved in order; nothing is dropped; delay ≤ budget except accounted overflow; deterministic given a seed.
- [x] **8.8 Simulator validity check:** simulate Mode 1 on m0 traces and compare attack accuracy and BO with **live** Mode 1 (Exp 2) → `results/exp3_sim/sim_validity.json`. This quantifies the sim-vs-live gap before we trust the simulation for Mode 2.
- [x] **8.9 SIMULATED sweep** (`cipherpeek eval exp3-sim`): K ∈ {2, 3, 4, 6}, P ∈ {1, 2, 4}, delay budgets from config. Retrained attacker (LORO on simulated defended traces) → within-set accuracy vs 1/K, set-level accuracy, overall top-1, BO, simulated TO → `results/exp3_sim/pareto.{json,png}`, every file labelled **SIMULATED**.
- *Amendment (P8, 2026-12-14, ADR-007; user decision):* templates dominate each **slot** for a quantile of their members' demand (coverage, swept 0.9 / 1.0), not a quantile of whole traces. Sites in the book are routed by **destination** (the client knows the site it connects to), and the trie routes the rest (and is an ablation in the sweep). Reason: prefix routing found the right set ~30–40 % of the time on our traces.
- [x] **8.10 Choose 2–3 operating points** using the rule in EXPERIMENTS Exp 3 (e.g. knee points) → `configs/mode2_points.yaml`. Show them to the user before Phase 9.
- [x] **8.11 Docs:** ADR-007 Accepted, ARCHITECTURE §6.6 final, PROGRESS (SIMULATED results, clearly labelled).

### Acceptance criteria
- [x] `make test` green, including the trie and simulator property tests.
- [x] `results/exp3_sim/pareto.json` + PNG and `sim_validity.json` exist, regenerated by command, labelled SIMULATED.
- [x] ADR-007 written; `configs/mode2_points.yaml` lists the chosen points with justification.

**Wrap-up:** commit `chore(progress): complete phase 8 — Mode 2 design & simulator`; tag `phase-08-done`; push.

---

## Phase 9 — Mode 2 live in the tunnel + Exp 3

**Goal:** Mode 2 running live on both tunnel ends for the chosen operating points; Mode 2 datasets collected; Exp 3 (LIVE) measured against the defense-aware attacker. **Act 3** runs live.

**Prerequisites:** Phase 8 ✅.

**Read first:** ADR-007 · `ARCHITECTURE.md` §6.3–§6.6 · `EXPERIMENTS.md` Exp 3 · `configs/mode2_points.yaml`.

### Tasks
- [x] **9.1 Mode 2 policy** on both ends: load sets, templates and the trie (hot-reload); per-page-load session detection (idle → active); the client feeds the direction prefix to the trie, picks a template, and sends `CONTROL{op:"template", id, session}`; each end shapes its own direction (fill with real data, pad, emit PAD for missing bursts, delay within budget); overflow tail; session end at idle.
- [x] **9.2 Edge cases:** prefix mismatch / re-matching; mode switch mid-session; tiny pages; very long pages; many parallel streams; template exhaustion.
- [x] **9.3 Tests:** unit (policy schedules dominate input, add-only); integration (byte-exact in Mode 2; live switching 0↔1↔2 during a download); live (every monitored site loads in Mode 2 with no breakage).
- *Amendment (P9, 2026-12-14, ADR-017):* the books load at tunnel start instead of hot-reloading. Every operating point with a book loads at once, so switching points is live (`PUT /mode {"mode":2,"config_id":…}`); a new book needs `make up`. A page load starts only with a new stream (OPEN) after `new_load_ms` of wire quiet, so a browser's close burst never starts a template. Trie routing decides once at `decide_ms` (no re-matching, as in ADR-007).
- [x] **9.4 Counters/gauges** for Mode 2; the dashboard Mode 2 switch is enabled. The template id appears only in the *operator* panel, never in the observer panel.
- [x] **9.5 Mode 2 datasets** (background, resumable): primary point 5 rounds × 6; secondary points 3 rounds × 4 (labelled "reduced" in reports). Pack and release.
- [x] **9.5b Interleaved overhead run** (`kind: overhead`): modes m0 / m1 / m2-primary alternate per site in the same session (3 rounds × 3 visits per mode), so TO compares like with like (`EXPERIMENTS.md` §3.4). Pack and release.
- [x] **9.6 Exp 3 LIVE** (`cipherpeek eval exp3`): per operating point, defense-aware attacker (LORO) → within-set accuracy vs 1/K, set-level accuracy, overall top-1, BO, TO; plus a comparison with the SIMULATED values for the same configs (sim-vs-live gap) → `results/exp3/`.
- [x] **9.7 Register** the m2 aware models and update `configs/live.yaml`.
- [x] **9.8 Act 3 rehearsal** (full Acts 1→2→3 in one sitting, no restarts). Update DEMO_RUNBOOK.
- [x] **9.9 Docs:** ARCHITECTURE §6.6 (as built), DATASET (m2 tags), PROGRESS measured results.

### Acceptance criteria
- [x] Integration + live tests green for Mode 2, including live switching across all three modes.
- [x] `uv run cipherpeek eval exp3` regenerates `results/exp3/*` (LIVE).
- [x] Full 3-act rehearsal done (evidence in the session log + screenshots).

**Wrap-up:** commit `chore(progress): complete phase 9 — Mode 2 live & exp3`; tag `phase-09-done`; push.

---

## Phase 10 — Evaluation harness + results write-up

**Goal:** **one command** regenerates every number and plot from stored traces; a clean-room reproducibility check; `docs/RESULTS.md` **generated** from JSON.

**Prerequisites:** Phase 9 ✅.

**Read first:** `EXPERIMENTS.md` (all) · `ARCHITECTURE.md` §15 · `RESEARCH.md`.

### Tasks
- [x] **10.1 `make eval`** (= `cipherpeek eval all`): Exp 1–4 + exp3-sim + overhead tables + combined Pareto (LIVE points overlaid on the SIMULATED curve) + dataset reports. Deterministic, with the total runtime logged. *(As built, ADR-018: the order and the commands live in `configs/results.yaml`; it also trains missing live models and ends with the index and RESULTS.md. The combined Pareto is Exp 3's `results/exp3/pareto_live_vs_sim.png` (SIMULATED grid + front, LIVE points, Mode 0/1 references); the overhead tables are rendered in RESULTS.md from `exp2/overhead_m1.json`, `exp3/metrics.json` and `exp3/overhead_interleaved.json`, so no duplicate JSON. Runtime → `results/repro/eval_runtime.json`.)*
- [x] **10.2 `results/index.json`:** every artifact with label, path and provenance. The dashboard results view reads it. *(Plus the command that writes each file and whether `make eval` regenerates it; live-only evidence is marked "cited as stored".)*
- [x] **10.3 Clean-room check:** clone into a temp dir → restore datasets from releases → `make setup eval` → compare result JSON hashes (excluding timestamps) → `results/repro/clean_room.json`. *(As built, ADR-018: `cipherpeek eval clean-room`; timing results are compared by their inputs only, figures by bytes for information. The parity traces were released for it.)*
- [x] **10.4 Report generator** (`cipherpeek report`): Jinja template + JSON → `docs/RESULTS.md` (methodology summary, tables, figures, limitations from `THREAT_MODEL.md` §8 and sim-vs-live, citations). A test asserts that every number in RESULTS.md appears in some results JSON. *(Also: the committed file equals a fresh render, and the template text holds no numbers.)*
- [x] **10.5 Poster/slides notes** (`docs/POSTER_NOTES.md`): key messages, figure list, numbers by reference only. *(A test keeps digits out of the file.)*
- [x] **10.6 Final citation pass** on `RESEARCH.md`; BibTeX for each paper in `docs/references.bib`.
- [x] **10.7 Dashboard results view** reads `results/index.json` and shows the final figures.

### Acceptance criteria
- [x] `make eval` from a clean checkout (with the restored dataset) reproduces the results (`results/repro/clean_room.json` shows matching hashes).
- [x] `docs/RESULTS.md` is generated, and the number-provenance test is green.
- [x] The results view shows all figures. *(`scripts/dashboard_screens.py --results`: 39 of 39 indexed figures shown and loaded.)*

**Wrap-up:** commit `chore(progress): complete phase 10 — eval harness & results`; tag `phase-10-done`; push.

---

## Phase 11 — Demo hardening & delivery

**Goal:** the demo survives the venue. That means a preflight check, a fallback ladder, labelled replay, venue calibration, the final README and runbook, and a cold-start dry run.

**Prerequisites:** Phase 10 ✅.

**Read first:** `DEMO_RUNBOOK.md` · `PRD.md` §5, NFR-4, NFR-6 · `brief §9–§10`.

**Ask the user (at kickoff):** will they get access to the venue network before the demo (for calibration)? Can they bring a phone hotspot as a backup uplink? How long is the slot, and will there be a projector or only the laptop screen?

### Tasks
- [x] **11.1 Preflight** (`make preflight` → `cipherpeek preflight`, `src/cipherpeek/preflight/`, `configs/preflight.yaml`; profiles live/replay/host for the ladder rungs): Docker up and healthy; tunnel connected; exit has internet egress; observer capturing on the right iface (MTU 1500, offloads off); all `configs/live.yaml` models load; console WS connected; one test load per mode (0/1/2) returns a prediction; disk space. Prints PASS/FAIL in roughly 2 minutes.
- [x] **11.2 Fallback ladder** (documented and tested): (A) live via venue Wi-Fi → (A′) live via phone hotspot → (B) REPLAY in Docker → (C) REPLAY host-only (no Docker). One command per rung. (A/A′ `make preflight`; B `make up-offline` + `make preflight PROFILE=replay`; C `make replay-host` + `make preflight PROFILE=host`. B and C run with Wi-Fi off by `scripts/ladder_offline.sh`; a plain `make up` fails offline because the build asks the registry.)
- [x] **11.3 Replay playlists** per act (mode-matched traces), with the REPLAY banner always visible. (`make playlists` = `cipherpeek demo playlists` from `configs/demo.yaml`: act1/act2/act3 from the interleaved overhead session, never trained on; the console reports `overhead`/`parity` traces as their site's kind.)
- [x] **11.4 Venue calibration** (`make calibrate ENV=<venue>`): small collection (e.g. 2 rounds × 3 visits × 12 sites per mode needed for the demo), retrain or fine-tune with home + venue data, evaluate on the held-out calibration round → `results/calibration/<env>.json`. Measure how long it takes. A timing-free model variant is the "no calibration" option. (Venue only on demo day, so rehearsed at home over the same hotspot a day later: `results/calibration/calib-rehearsal.json`, all 3 modes, time and MB per mode; `make calibrate-apply` / `make models-no-timing` + `make up`; the timing-free models were run live through the preflight and reverted. ADR-019.)
- [x] **11.5 Judge kiosk flow:** big site picker, one-click visit, act presets (mode + attacker per act), and a reset button. (Act row from `configs/demo.yaml`: `POST /api/act` — live: mode + attacker; replay: the act's playlist against its attacker, works without the tunnel client; `POST /api/reset` — live source, Mode 0, baseline, empty dashboard. `docs/screenshots/p11-kiosk-1920.png`.)
- [x] **11.6 README final:** overview, fresh-machine setup, collect/train/eval/demo commands, threat model summary, limitations, credits and citations. (Fresh clone from GitHub in a temp dir → `make setup` + `make test` green after two fixes it found: `/data/` ignore anchored to the root, a test's hidden-dir filter; `make restore-data` added.)
- [x] **11.7 DEMO_RUNBOOK final:** a 3-minute script; Q&A answers **re-checked against what was actually built** (edit any that are no longer true); troubleshooting table. (A 5-minute script per the user's slot; the morphing / overhead / limits answers edited; hotspot first; both screen layouts.)
- [ ] **11.8 Backup video** (👤 manual, guided): record the full 3-act demo per the runbook.
- [x] **11.9 Cold-start dry run:** restart the Mac → follow only the runbook → all 3 acts. Log issues, fix them, repeat once. (2026-12-15: run 1 from a restarted Mac; four issues logged and fixed (ADR-019 amendment: truth bound at the navigation, after-load window 10 s, Source → Replay meets the act's model; runbook: always Reset, one act click then a pick, live UNKNOWNs); run 2 after `make down` with the user reading only the runbook: every act as scripted. Logs in `logs/dryrun-20261215/`, PROGRESS session log.)

### 👤 Manual steps
- Record the backup video: press ⌘⇧5 → "Record Entire Screen" → Options: microphone if you want narration → Record → run the demo → stop from the menu bar. Store it outside git (or as a release asset).
- If venue network access exists before the demo: run `make calibrate ENV=venue` there (Claude will walk you through it).

### Acceptance criteria
- [x] `make preflight` all PASS from a cold start. (15/15 in 41 s, 3 min after a Mac restart with Docker auto-started: `logs/preflight/20261214T201314Z-live.json`; repeat run 15/15 in 35 s.)
- [x] Every fallback rung demonstrated once (session-log evidence). (A′ in every live run, the Mac being on the hotspot; B and C with Wi-Fi off; D is the video of 11.8. Rung A is the same commands on the venue's Wi-Fi: only possible on demo day.)
- [x] README fresh-machine steps verified (at minimum: a fresh clone in a temp dir → `make setup test`). (Clone from GitHub, 582 passed + 1 skip after two fixes.)
- [x] Dry run completed using only DEMO_RUNBOOK.md. (Run 2: the user followed the runbook on GitHub, §2 steps 4–5 and §3 to the Reset; the commands of §2 step 2 ran as written.)

**Wrap-up:** commit `chore(progress): complete phase 11 — demo hardening`; tag `phase-11-done`; push. Tell the user the core project is complete and the stretch phases are optional.

---

## Phase S1 — Stretch: 1D-CNN (Deep Fingerprinting)
**Goal:** a DF-style 1D-CNN (PyTorch, Apple MPS) on the sequence representation, evaluated in the same harness.
- [ ] Add `torch` (optional dependency group `cnn`); `cipherpeek.models.cnn` with a DF-style architecture (cite Sirinam et al. 2018).
- [ ] LORO CV on m0/m1/m2; add the CNN to Exp 1–3 outputs (`results/exp*/…cnn…`).
- [ ] Optional live use if latency fits (measure).
- [ ] Acceptance: `make eval` includes the CNN; results labelled; tests green.

## Phase S2 — Stretch: LLM track (Exp 5, self-hosted)
**Goal:** test whether the same tunnel masks streamed-LLM prompt topics (Whisper Leak style) against a **self-hosted** model.
- [ ] 👤 Install Ollama (or similar) and pull a small model (Claude gives exact steps); a TLS reverse proxy container on egressnet in front of it, so traffic goes browser/client → tunnel → exit → TLS → model.
- [ ] Prompt set: ~5 topic categories × ~25 prompts (`configs/llm_prompts.yaml`), streamed responses, collected per mode (0/1/2) via a Python streaming client through SOCKS.
- [ ] Topic classifier on traces → topic AUPRC per mode; TTFT overhead per mode → `results/exp5/`.
- [ ] Acceptance: `cipherpeek eval exp5` regenerates outputs; cite Whisper Leak and PromptEcho as RESEARCH.md says.

## Phase S3 — Stretch: leakage estimates + multi-tab
- [ ] Information-theoretic leakage estimate per mode, following the HTTP/2 paper's blueprint (`results/leakage/`).
- [ ] A multi-tab experiment (two concurrent loads) to quantify the drop, framed as a limitation (`results/multitab/`).
