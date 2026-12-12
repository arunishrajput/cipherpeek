# CipherPeek — Progress

> Single source of truth for build status. Claude Code updates it at the end of **every** session (see the CLAUDE.md session protocol).
> Legend: ⬜ not started · 🟡 in progress · ✅ done · ⛔ blocked

## Current status
- **Current phase:** none in progress. Phase 0 is ✅ (with the first green CI run deferred; see Pending manual actions).
- **Next action:** start **Phase 1 — Encrypted multiplexed tunnel (Mode 0)** (`docs/BUILD_PLAN.md` → "Phase 1").
- **Last updated:** 2026-12-12 (Phase 0 session)

## Phase tracker
| Phase | Title | Status | Tag | Completed |
|---|---|---|---|---|
| 0 | Bootstrap & environment | ✅ (CI run deferred) | `phase-00-done` | 2026-12-12 |
| 1 | Encrypted multiplexed tunnel (Mode 0) | ⬜ | — | — |
| 2 | Observer capture, trace schema, segmenter, threat-model tests | ⬜ | — | — |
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
- [ ] **Fix the GitHub Actions billing hold** (`docs/SETUP.md` §3F). GitHub refuses to start CI jobs on the private repo: "recent account payments have failed or your spending limit needs to be increased". Runs 49006302349 and 49007552551 were never started. Once fixed, tell Claude "billing fixed"; Claude then re-runs CI (`gh run rerun 49007552551` or a new push), confirms it's green with `gh run watch`, and ticks the Phase 0 CI criterion in `docs/BUILD_PLAN.md`. This doesn't block Phase 1, because `make lint test` (exactly what CI runs) is green locally.
- [ ] **Before Phase 3:** power settings for long runs (`docs/SETUP.md` §3B). Not needed yet.
- [ ] **Before demo day (Phase 11):** Docker Desktop → Settings → General → "Start Docker Desktop when you sign in" (currently off).

## Handoff notes for next session
- **Repo:** https://github.com/arunishrajput/cipherpeek (private), branch `main`, tag `phase-00-done`. Commits go directly on `main`.
- **Toolchain (verified):** Python 3.12.14 via uv, all deps locked in `uv.lock` (no pins needed on arm64). Docker Desktop engine 29.10.1 / Compose v5.8.1 / VM kernel 7.0.14-linuxkit, 12 CPUs, 15 GiB. Playwright 1.66.0 → Chromium 160.0.8195.19 (build 1259), launched with `channel="chromium"` (full binary, ADR-011). Full table in `docs/SETUP.md` §1.
- **Base image:** `cipherpeek/base:dev` (arm64) from `deploy/docker/base.Dockerfile`. It currently has tools only (TShark 4.0.17, iperf3, ethtool, tcpdump, iproute2, procps, curl) and a build context of `deploy/docker`. Phase 1 must add the cipherpeek package, which means switching the build context to the repo root and adding a `.dockerignore` that excludes `.venv`, `data`, `artifacts`, `certs` and `node_modules`.
- **Offloads are mandatory.** Without `ethtool -K eth0 tso off gso off gro off` on **both** ends, captures show 65 226-byte super-frames. With them off, the maximum is 1514/1448 (`results/spike/mtu_offload.json`). Phase 1's `scripts/net/disable_offloads.sh` must run in the client and exit containers at startup (needs `cap_add: NET_ADMIN`).
- **For Phase 2 (capture):** (1) tshark live capture writes a temporary pcapng to `/tmp` inside the container, so the observer must not persist it: use `dumpcap -w - | tshark -r -`, or a tmpfs that is wiped. (2) tshark keeps dissecting after SIGINT, so wait for its final `N packets captured` line. Both are recorded in ADR-003.
- **pytest:** markers are auto-applied by folder (`tests/conftest.py`), so `tests/integration/**` is always `integration` even if a test forgets its marker. `make test-int` / `make test-live` treat "no tests collected" (exit 5) as OK.
- **Permissions:** `.claude/settings.json` (committed) allowlists routine commands. `make clean` asks; `rm -rf`, force-push and `reset --hard` are denied.
- Earlier planning decisions still stand: single-Mac topology (ADR-002), Claude proposes sites in P3 for the user to approve, LLM track = stretch S2 self-hosted.

## Measured results
- **P0 MTU/offload spike** (`results/spike/mtu_offload.json`, verdict **PASS**). These are environment-feasibility numbers, not CipherPeek metrics:
  - Offloads default: max frame.len 65226, max tcp.len 65160 in the data direction (sender and receiver side). Fails the pass condition, as expected.
  - Offloads off (`tso gso gro off` on both containers): max frame.len 1514, max tcp.len 1448 in both directions; tshark dropped 0 packets. iperf3 throughput 9.12 Gbit/s (b→a) and 9.04 Gbit/s (a→b), versus 82.39 / 80.25 Gbit/s with default offloads.

## Known issues / tech debt
- **CI never ran** because of the GitHub billing hold (see Pending manual actions). The workflow file is untested on GitHub's runners, so the first real run may surface runner-specific issues (e.g. uv cache, `make` on ubuntu-latest).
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
