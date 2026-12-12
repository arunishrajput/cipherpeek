# CipherPeek — Progress

> Single source of truth for build status. Claude Code updates it at the end of **every** session (see the CLAUDE.md session protocol).
> Legend: ⬜ not started · 🟡 in progress · ✅ done · ⛔ blocked

## Current status
- **Current phase:** none. The planning docs are written and nothing is built yet.
- **Next action:** start **Phase 0 — Bootstrap & environment** (`docs/BUILD_PLAN.md` → "Phase 0").
- **Last updated:** 2026-12-12 (planning session)

## Phase tracker
| Phase | Title | Status | Tag | Completed |
|---|---|---|---|---|
| 0 | Bootstrap & environment | ⬜ | — | — |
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
- [ ] None before Phase 0 starts. During Phase 0 you'll be asked to open Docker Desktop and set its resources (steps in `docs/SETUP.md` §3).

## Handoff notes for next session
- Git is **not initialised yet**. Phase 0 task 0.1 runs `git init`, makes the first commit (these docs + the brief) and creates the private GitHub repo `cipherpeek`.
- Decisions the user made in the planning session (2026-12-12):
  - Topology: **everything on this MacBook**. Client, exit and observer run in Docker Desktop containers; the browser and console run on the host (ADR-002).
  - Sites: **Claude proposes** 12 monitored + ~20 unmonitored in `configs/sites.yaml` (Phase 3), and the user approves.
  - LLM track: **stretch phase S2, self-hosted** model behind TLS.
  - Repo: **private** GitHub repo named `cipherpeek`.
- Citations checked on 2026-12-12: Chameleon = arXiv:2608.20160 (it does use radix-trie synchronisation over packet-direction prefixes); the HTTP/2 paper = CCS '26 (arXiv:2609.05119). Details in `docs/RESEARCH.md`.
- Environment snapshot (2026-12-12): macOS 27.2.1, Apple M4 Pro, 24 GB RAM. Installed: git 2.54, gh 2.107 (logged in), uv 0.13.14, Python 3.11 + 3.15 (we'll pin 3.12 via uv), Docker Desktop 29.10 (installed, **not running**), tshark 5.0, Node 26 / npm / pnpm, UTM. The user is already in the `access_bpf` group, and Playwright Chromium builds are cached.

## Measured results
_None yet. Only copy numbers from `results/**.json`, and cite the file path next to each one._

## Known issues / tech debt
_None yet._

## Session log
### 2026-12-12 — Planning session (no phase)
- Read the brief, checked the machine's toolchain, and got answers to 4 setup questions from the user (topology, sites, LLM track, repo visibility).
- Verified the two citations the brief flagged.
- Wrote: CLAUDE.md, PROGRESS.md, README.md, .gitignore, docs/{PRD, ARCHITECTURE, THREAT_MODEL, BUILD_PLAN, EXPERIMENTS, DATASET, DECISIONS, RESEARCH, SETUP, DEMO_RUNBOOK}.md.
- No code was written and no git repo exists yet (both are Phase 0 work).
