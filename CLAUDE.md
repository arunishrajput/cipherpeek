# CipherPeek — Claude Code project memory

CipherPeek is two things: (1) a live **website-fingerprinting attack** run by a passive observer that sees only `(time, direction, length)` of an encrypted tunnel, and (2) a **two-ended traffic-morphing tunnel** with Mode 0 (off), Mode 1 (naive padding) and Mode 2 (Chameleon-inspired morphing). The tunnel is evaluated against an attacker that retrains on defended traffic and is shown on a SOC-style live dashboard.

**Status: the core project is complete (phases 0–11).** Work from here is maintenance, or an optional stretch phase (S1–S3). The maintainer doesn't write code; Claude Code makes the changes, one phase or change per session.

## Where things are

| Need | Read |
|---|---|
| What's done, what's next, handoff notes | `PROGRESS.md` (**always read first**) |
| Current phase tasks + acceptance criteria | `docs/BUILD_PLAN.md` (only your phase's section) |
| Requirements (FR/NFR IDs) | `docs/PRD.md` |
| Design: topology, ports, framing, schemas, APIs | `docs/ARCHITECTURE.md` |
| Threat-model rules + the tests that enforce them | `docs/THREAT_MODEL.md` |
| Collection protocol, browser flags, data layout | `docs/DATASET.md` |
| Experiment protocols + metric formulas | `docs/EXPERIMENTS.md` |
| Why things are the way they are (ADRs) | `docs/DECISIONS.md` |
| Papers and citation status | `docs/RESEARCH.md` |
| Machine setup + manual steps | `docs/SETUP.md` |
| Demo walkthrough + Q&A | `docs/DEMO_RUNBOOK.md` |
| Original intent (source of truth) | `cipherpeek-project-brief.md` (cited as "brief §N") |

To read only your phase: `grep -n '^## Phase' docs/BUILD_PLAN.md`, then Read with offset/limit.

## Session protocol

### Start ("Start the next phase", "continue", "resume")
1. Read `PROGRESS.md`.
2. Run `git status`, `git log --oneline -10` and `git tag` and reconcile them with PROGRESS.md. If a phase is 🟡 or the tree is dirty, **resume** it from its first unchecked task. Never redo checked tasks.
3. Otherwise the next phase is the first ⬜ row in the tracker. Read its BUILD_PLAN section plus the docs it lists under **Read first**, and nothing more.
4. Check "Pending manual actions" in PROGRESS.md. If any of them blocks this phase, sort it out with the user first.
5. Run `make test` (from Phase 0 on). If it fails, fix that before new work and log it.
6. Post a short kickoff: phase goal, task list, assumptions, and which manual steps you'll need. Ask the phase's **Ask the user** questions now, not halfway through.
7. Mark the phase 🟡 in PROGRESS.md and commit `chore(progress): start phase N`. In Phase 0, git doesn't exist until task 0.1, so make this commit right after 0.1.

### During the phase
- Work task by task in BUILD_PLAN order. Tick checkboxes as you go, and make a small, green commit after each task.
- Push after big milestones as well as at wrap-up.
- If reality contradicts the plan, stop. Explain the problem, propose a change, record it as an ADR in `docs/DECISIONS.md`, and update BUILD_PLAN/ARCHITECTURE. Never diverge silently.
- Long jobs (collection, sweeps) run in the background under `caffeinate -i` and must be resumable. Before waiting on one, write its command, log path and resume instructions into the PROGRESS.md handoff notes.
- If context or time runs short, stop cleanly at a task boundary, commit, and record the exact resume point. Never leave work uncommitted.

### Wrap-up (end of every session, even a partial one)
1. Verify every acceptance criterion with evidence (commands run, output, file paths).
2. Update `PROGRESS.md`: the tracker row (✅ + tag + date, or 🟡 + resume point), Current status, Handoff notes (concrete), Pending manual actions, Measured results (copied from `results/**.json`, with the path), Known issues, and a session-log entry.
3. Update ARCHITECTURE / DECISIONS / DATASET / SETUP if anything changed. Tick BUILD_PLAN checkboxes and extend the command table below.
4. `make lint test` must be green. Then commit `chore(progress): complete phase N — <title>`.
5. If the phase is complete: `git tag phase-NN-done && git push origin main --tags`. Otherwise just `git push`.
6. Final message: what was built, the evidence, any pending manual steps, then: *"You can now `/clear` and say **Start the next phase**."*

**One phase per session.** Don't start the next phase unless the user explicitly asks.

## Hard rules (MUST)
1. **Threat model.** The observer path (capture → segmenter → features → models → live inference → observer panel) handles only `(t, direction, length)`. Payloads, DNS, SNI, HTTP headers, real-site IPs/ports and hostnames never enter traces, features, models, observer logs or the observer's WebSocket output. Keep `tests/threat_model/` green, and never weaken those tests to make something pass.
2. **Honest numbers.** Never hard-code, guess or "expect" a metric in code, UI, docs or commit messages. Every number comes from a harness output in `results/`, cited by path. The UI shows "—" until a value has been measured. Label simulated results **SIMULATED** and replayed data **REPLAY**.
3. **One shared segmenter and one shared feature extractor** for training and live use. Both carry versions (`SEGMENTER_VERSION`, `FEATURE_VERSION`). Changing either bumps its version and invalidates dependent models.
4. **Split by collection round**, never by random trace.
5. **Defenses only add** bytes, packets or delay. They never drop or reorder real data. Mode switching happens live, without restarting the browser or the tunnel.
6. **Ethics.** Capture only our own tunnel traffic in our own containers. Visit public landing pages only, at modest rates. Never sniff a shared network.
7. **Never commit** `data/`, `artifacts/`, `certs/`, pcaps, net-logs or secrets. Datasets and models are backed up as GitHub release assets (see `docs/DATASET.md`).
8. Make no "first ever" claims, and cite papers exactly as `docs/RESEARCH.md` says.

## Manual steps for the user
The user relies on you for anything technical. When a human really is needed (GUI apps, OS permissions, accounts, physical actions):
- Say **why**, then give **numbered** steps with exact clicks or commands. For terminal commands, suggest `! <command>` so the output lands in this session.
- Wait for the user's confirmation, then **verify it yourself** (e.g. `docker info`).
- Record anything still open under "Pending manual actions" in PROGRESS.md.

## Engineering conventions
- Python 3.12 via **uv**, src layout (`src/cipherpeek/`), CLI `uv run cipherpeek <cmd>` (typer).
- **ruff** for lint and format. Use **pytest** markers `unit` (default), `threat_model`, `integration` (needs the Docker stack), and `live` (needs internet + real sites). Use hypothesis for property tests.
- Type hints everywhere. Schemas are dataclasses or pydantic. Shared segmenter and feature code is pure functions with no global state.
- Tunables live in `configs/*.yaml`; no magic numbers in code. Seeds are fixed and recorded in results.
- Commits follow Conventional Commits (`feat(tunnel): …`, `fix(capture): …`, `test: …`, `docs: …`, `chore: …`), go directly on `main`, and are small and green.
- The dashboard lives in `dashboard/web` (React + Vite + TS), builds to `dist/`, and is served by the console. No CDNs or remote fonts at runtime.
- Prefer the boring, simple solution, and build only what the current phase asks for.
- Skills that help: `frontend-design` for the dashboard (Phase 6), `test-driven-development` for core logic, `debugging-and-error-recovery` when stuck.

## Commands (extend as phases land)
| Command | Purpose | Since |
|---|---|---|
| `make doctor` | Check the toolchain and Docker health | P0 |
| `make setup` | `uv sync` + Playwright Chromium | P0 |
| `make lint` / `make fmt` / `make test` | Ruff / format / unit + threat-model tests | P0 |
| `make test-int` | Starts the stack + test `origin` (compose profile `test`), then runs the integration tests | P0, P1 |
| `make test-live` | Live tests (need `make up` + internet), e.g. `uv run pytest -m live -k browser_smoke` | P0, P1 |
| `make help` / `make clean` | List targets / remove caches only (never `data/`, `artifacts/`, `certs/`) | P0 |
| `uv run cipherpeek version` | CLI smoke check | P0 |
| `uv run python scripts/smoke_browser.py` | Playwright Chromium loads example.com directly; prints title + version | P0 |
| `./scripts/spike_mtu.sh` | Re-run the Docker MTU/offload spike (~3–4 min) → `results/spike/` | P0 |
| `make certs` | Create the exit cert/key + pinned fingerprint in `certs/` (keeps existing ones; `uv run cipherpeek tunnel gen-certs --force` replaces them) | P1 |
| `make up` / `make down` | Build (cached) + start client, exit & observer, returning once all are healthy (tunnel up, capture running) / stop and remove everything | P1, P2 |
| `make ps` / `make logs` / `make rebuild` | Status + health / last 200 log lines (`make logs ARGS=-f` to follow) / rebuild the image + recreate containers | P1 |
| `curl -s 127.0.0.1:7001/status` · `curl -s 127.0.0.1:7003/stats` | Client tunnel state, streams, counters · exit sessions, streams, counters | P1 |
| `curl -s --socks5-hostname 127.0.0.1:1080 https://example.com` | Browse through the tunnel by hand | P1 |
| `uv run cipherpeek tunnel client\|exit` | The tunnel processes (compose runs them in the containers) | P1 |
| `uv run cipherpeek observer serve` | The observer: capture + segmenter + recording API/WS on :7002 (compose runs it in the `observer` container) | P2 |
| `uv run cipherpeek observer tail [--packets] [--count N]` | Print the observer's live WS stream: packet batches (or every packet) and segment start/end | P2 |
| `curl -s 127.0.0.1:7002/status` · `curl -s 127.0.0.1:7002/idle` | Observer state: capture counters, pipeline lag, segmenter, active recording · seconds since the last tunnel packet | P2 |
| `uv run python scripts/segmentation_probe.py [--analyze data/probe/phase2/<run>]` | Load 5 real sites ×3 through the tunnel and measure gaps/tails/stragglers + candidate segmenter cuts → `results/phase2/segmentation_probe.json` (~8 min, needs `make up` + internet) | P2 |
| `uv run python scripts/capture_latency.py` | dumpcap vs tcpdump capture-to-parse lag → `results/phase2/capture_latency.json` (~1 min, needs the `make test-int` stack) | P2 |
| `uv run cipherpeek collect probe --env home-wifi [--only a,b] [--no-spares]` · `… --summarise data/probe/phase3/<run_id>` | Load each candidate site 3× with the real visit procedure + quality rules → `results/phase3/site_probe.json` (~30 min, needs `make up` + internet) · rebuild that JSON from a saved run | P3 |
| `uv run cipherpeek collect leakcheck [--only a,b] [--show-hosts]` | Net-log an idle browser + one visit per site; assert every connection goes through SOCKS (no direct TCP, QUIC/UDP or host DNS) → `results/phase3/leakcheck.json`; `--show-hosts` prints non-page hosts to the terminal only | P3 |
| `uv run cipherpeek collect run --env home-wifi --mode-tag m0 --rounds 5 --visits 6 --unmonitored-visits 2 [--only a,b] [--first-round N] [--retry-exhausted]` | Collect rounds into `data/traces/…` + `data/index.jsonl`. Resumable: re-run the same command. Exit 2 = slots exhausted or a site blocked. `--mode-tag pilot-m0` keeps a pilot apart | P3 |
| `caffeinate -i ./scripts/collect_resilient.sh <collect run args> > logs/collect-m0.log 2>&1` | Unattended long collection: re-runs `collect run` after a stack failure (`CPK_RETRIES`, default 5) | P3 |
| `uv run cipherpeek data report --mode-tag m0 [--env E] [--min-ok 30] [--out-dir D]` | Dataset report from the index + trace files → `results/dataset/report_<tag>.json` + 4 PNGs (counts, reasons, distributions, integrity, data hash, P3 criteria) | P3 |
| `uv run cipherpeek data pack --mode-tag m0 --env home-wifi` · `uv run cipherpeek data unpack <archive> [--data-dir D]` | `data/archives/cipherpeek-data-<tag>-<env>-<date>.tar.zst` + `.sha256` for a release asset · verify sha256, restore, merge index lines (DATASET §9) | P3 |
| `uv run cipherpeek train --env home-wifi --mode-tag m0 [--algo rf --algo xgb] [--no-live]` | Train + register the open-world final + early models per algo (search on the open-world folds, τ = best F1) → `artifacts/models/<id>/`; updates `configs/live.yaml` (~20 s) | P4 |
| `uv run cipherpeek models list` · `uv run cipherpeek models check` | List the registry · load every `configs/live.yaml` model with the live version checks (feature + segmenter) | P4 |
| `uv run cipherpeek eval exp1` · `… eval exp4` · `… eval latency` | Exp 1 (nested LORO: full / no-timing / early + shuffled-label control) → `results/exp1/` · Exp 4 (open world) → `results/exp4/` · extract + predict per trace for the live models → `results/perf/inference_latency.json` (~1 min each; selectors in `configs/experiments.yaml`) | P4 |
| `uv run python tests/unit/test_features_tabular.py --regen` | Regenerate the feature golden vector after an intentional extractor change (bump `FEATURE_ALGO` first) | P4 |
| `uv run cipherpeek demo visit <site_id\|https://…> [--json]` | Open one page through the tunnel in the shared launcher, **headed**, fresh profile; closes once the observer has cut the load (needs `make up`). Watch with `cipherpeek observer tail` (prints early/final top-3 or UNKNOWN, `source`) | P5 |
| `curl -s 127.0.0.1:7002/models` · `curl -s -XPOST 127.0.0.1:7002/model -H 'content-type: application/json' -d '{"mode_tag":"m0","attacker":"baseline","algo":"xgb"}'` | Loaded models + active pair · hot-swap (applies from the next segment) | P5 |
| `uv run cipherpeek demo playlist <name> --env home-wifi [--mode-tag m0] [--sites a,b] [--rounds r05] [--per-site 1] [--seed 0]` | Label-free replay playlist → `data/playlists/<name>.json` (play order printed to the terminal only) | P5 |
| `curl -s -XPOST 127.0.0.1:7002/source -H 'content-type: application/json' -d '{"kind":"replay","playlist":"<name>","speed":1}'` · `… -d '{"kind":"live"}'` | Replay in the observer container (REPLAY-labelled messages; recording refused meanwhile) · back to live capture | P5 |
| `uv run cipherpeek observer serve --source replay --playlist data/playlists/<name>.json [--speed 2] [--loop]` | Host-only replay (fallback rung C): no capture, Docker may be stopped; binds 127.0.0.1:7002 | P5 |
| `caffeinate -i ./scripts/collect_parity.sh > logs/collect-parity.log 2>&1` · `uv run cipherpeek eval parity` | Headed vs headless parity rounds (kind `parity`, tag `parity-m0`, ~15 min, resumable) · score the live models on them → `results/phase5/parity_check.json` | P5 |
| `uv run cipherpeek eval live-e2e --env home-wifi` | Every monitored site once through the headed demo launcher; live predictions vs truth + per-inference latency → `results/phase5/live_e2e_m0.json`, `results/perf/live_latency.json` (~3 min, needs `make up` + internet) | P5 |
| `make web` · `make web-dev` | Build the dashboard (`npm ci` + type-check + Vite) into `dashboard/web/dist/` · Vite dev server on :5173 proxying the console | P6 |
| `uv run cipherpeek console serve` (`make console`) | The dashboard at http://127.0.0.1:8080: observer WS + client/exit/observer status → one UI WebSocket, demo visits (shared headed launcher), mode/attacker/source switches, results view (needs `make up` + `make web`) | P6 |
| `uv run cipherpeek eval baselines` | Median m0 page-load time per site → `results/baselines/page_load_m0.json` (the live TO gauge's reference) | P6 |
| `uv run python scripts/dashboard_screens.py [--act1 github,rust,debian]` | Screenshots of every dashboard state → `docs/screenshots/p6-*.png` (fails on browser console errors) · Act 1 rehearsal from the site picker → `results/phase6/act1_rehearsal.json` (~3 min, needs `make up` + `make web` + internet) | P6 |
| `curl -s -XPUT 127.0.0.1:7001/mode -H 'content-type: application/json' -d '{"mode":1}'` · `curl -s 127.0.0.1:7001/status` · `curl -s 127.0.0.1:7003/stats` | Switch both tunnel ends live (0 off, 1 naive padding; 409 unavailable/refused, 504 no ack) · `mode_client`/`mode_exit`/`mode_tag`/`synced`, counters incl. pad/dummy/delay · the exit's mode tag per session | P7 |
| `uv run cipherpeek collect run --env home-wifi --mode-tag m1-62992b9a --rounds 5 --visits 6 --unmonitored-visits 1` | Mode 1 dataset (the run switches the tunnel into the tag's mode, refuses a tag the tunnel doesn't have, writes `data/defense_configs/<id>.json`); `pilot-m1-<id>` keeps a pilot apart | P7 |
| `uv run cipherpeek eval exp2` · `uv run cipherpeek eval size-hist` | Exp 2: m0 LORO / zero-shot baseline on Mode 1 / defense-aware LORO, drop + rebound, importance shift, `overhead_m1.json` → `results/exp2/` · Mode 1 packet lengths vs the buckets → `results/phase7/mode1_size_hist.{json,png}` (~1–2 min, no stack) | P7 |
| `uv run cipherpeek train --env home-wifi --mode-tag m1-62992b9a` | Register the defense-aware Mode 1 models (final + early per algo); adds `(m1-62992b9a, aware, …)` to `configs/live.yaml` and keeps the m0 entries (then `make up`) | P7 |
| `uv run python scripts/shaper_regression.py capture --label pre-a\|pre-b\|post` · `… compare` | Mode 0 before/after the shaper refactor on the test origin → `results/phase7/mode0_regression.json` (stack + test origin) | P7 |
| `uv run python scripts/dashboard_screens.py --act2 github,python` | Act 2 rehearsal from the dashboard (Mode 1 baseline, then defense-aware; nothing restarted) → `results/phase7/act2_rehearsal.json` + `docs/screenshots/p7-act2*` (~3 min, needs `make up` + `make web` + internet) | P7 |
| `uv run cipherpeek mode2 sets` | Mode 2 anonymity sets per K (exhaustive, min padding; stability across rounds; `group_hint` cost for comparison) → `artifacts/mode2/sets_K<k>.json` + `results/exp3_sim/sets.json` (~15 s) | P8 |
| `uv run cipherpeek eval sim-validity` | Mode 1 SIMULATED on the m0 traces vs LIVE Mode 1 (attacks + traffic) → `results/exp3_sim/sim_validity.json` (~3 min) | P8 |
| `caffeinate -i uv run cipherpeek eval exp3-sim [--only NAME] [--fresh]` | SIMULATED Mode 2 sweep K × P × delay × coverage + ablations, retrained attacker → `results/exp3_sim/pareto.{json,png}` + `configs/mode2_points.yaml`; resumable (points cached in `artifacts/exp3_sim/`, ~26 s each) | P8 |
| `uv run cipherpeek mode2 build` | Template books (all m0 rounds) for the points in `configs/mode2_points.yaml` → `artifacts/mode2/templates_<config_id>.json` (what P9's tunnel loads) | P8 |
| `curl -s -XPUT 127.0.0.1:7001/mode -H 'content-type: application/json' -d '{"mode":2}'` · `… -d '{"mode":2,"config_id":"8a00befa"}'` · `curl -s 127.0.0.1:7001/status` | Mode 2 live: the primary point (`m2-794bb4c0`) · another point by its live config id · `variants`, `mode2` (operator-side: point, current load's template, routing, cells, max hold) | P9 |
| `uv run cipherpeek collect run --env home-wifi --mode-tag m2-794bb4c0 --rounds 5 --visits 6 --unmonitored-visits 1` | Mode 2 dataset at the primary point (the run selects the tag's point live); secondaries `m2-8a00befa` / `m2-3425320e` with `--rounds 3 --visits 4 --unmonitored-visits 0`; `pilot-m2-<cfg>` for a pilot | P9 |
| `uv run cipherpeek collect overhead --env home-wifi --modes m0,m1-62992b9a,m2-794bb4c0 --rounds 3 --visits 3` | Interleaved overhead run (kind `overhead`, tags `overhead-<tag>`; the tunnel switches live per visit; resumable) | P9 |
| `uv run cipherpeek eval exp3` | Exp 3 LIVE per operating point (LORO attack, set-level / within-set vs 1/K, BO vs m0, Mode 2 live stats, sim-vs-live gap) + interleaved TO → `results/exp3/` (~2–5 min, no stack) | P9 |
| `uv run pytest -m live -k mode2` | Live: every monitored site loads in Mode 2, routed to its own set, exit in sync (~3 min, needs `make up` + internet) | P9 |
| `caffeinate -i ./scripts/collect_p9_rest.sh > logs/collect-p9-rest.log 2>&1` | The secondary Mode 2 points (3 × 4 each) then the interleaved overhead run, unattended and resumable (~3.5 h) | P9 |
| `uv run python scripts/dashboard_screens.py --act3 github,python` | Acts 1 → 2 → 3 from the dashboard in one sitting (needs the m2 aware models: `cipherpeek train --mode-tag m2-794bb4c0`, then `make up`) → `results/phase9/act3_rehearsal.json` + `docs/screenshots/p9-*` (~6 min) | P9 |
| `make eval` (= `uv run cipherpeek eval all`) | Every offline result from the stored traces in the order of `configs/results.yaml` (trains `configs/live.yaml` models a fresh clone lacks), then `results/index.json` + `docs/RESULTS.md`; per-step runtime → `results/repro/eval_runtime.json` (~4.5 min with the sweep cache; no stack). Commit `results/` + `docs/RESULTS.md` together | P10 |
| `uv run cipherpeek eval index` · `uv run cipherpeek report` | `results/index.json` (every results file: label, provenance, command, regenerated or not) · `docs/RESULTS.md` from the JSON (never edit it by hand) | P10 |
| `caffeinate -i uv run cipherpeek eval clean-room [--workdir D]` | Clone HEAD (tree must be clean) → `make setup` → restore every release in `configs/results.yaml` → `make eval` from scratch → compare canonical JSON hashes → `results/repro/clean_room.json` (~1 h; keeps the clone in `D/cleanroom-<run_id>`, delete it by hand) | P10 |
| `uv run python scripts/dashboard_screens.py --results` | The results view only (no stack needed): every figure of `results/index.json` shown and loaded, 0 console errors → `docs/screenshots/results-*` (needs `make web`) | P10 |
| `uv run python scripts/dashboard_screens.py --replay [act1,act2a,…]` | The committed screenshots: each act replayed by a host-only observer (no Docker; port 7002 free; needs `make playlists` + `make web`) → `docs/screenshots/replay-<act>-1920x1080.png` (~2 min) | P11 |
| `make preflight [PROFILE=live\|replay\|host] [SITE=<id>]` (= `uv run cipherpeek preflight`) | Is the demo ready? PASS/FAIL per check; live = one demo visit per mode through the console (~1 min, needs `make up` + `make console` + internet), replay/host = one replayed trace (seconds) → `logs/preflight/<ts>-<profile>.json` | P11 |
| `make playlists` (= `uv run cipherpeek demo playlists`) | The act1/act2/act3 replay playlists from `configs/demo.yaml` (interleaved overhead session, never trained on) → `data/playlists/` | P11 |
| `make up-offline` · `make replay-host ACT=act1` | Rung B: start the built image without building (works with no internet) · rung C: host-only observer replaying an act (no Docker; then `make console`) | P11 |
| `./scripts/ladder_offline.sh` | Turns Wi-Fi OFF, checks rungs B and C with the preflight, turns Wi-Fi back on + `make up` (needs the console running; user OK first) → `logs/ladder-offline-<ts>.log` | P11 |
| `curl -s -XPOST 127.0.0.1:8080/api/act -H 'content-type: application/json' -d '{"act_id":"act3b"}'` · `curl -s -XPOST 127.0.0.1:8080/api/reset` | An act preset (live: mode + attacker; replay: the act's playlist + attacker) · back to the Act 1 start, empty dashboard | P11 |
| `make calibrate ENV=<env>` (= `caffeinate -i ./scripts/calibrate.sh <env> [--collect-only]`) · `uv run cipherpeek calibrate fit --env <env>` | Collect per demo mode on this network (`configs/calibration.yaml`), then score home / timing-free / home+new network on its held-out round → `results/calibration/<env>.json` (resumable; nothing else on the tunnel) | P11 |
| `make calibrate-apply ENV=<env>` · `make models-no-timing` | Register + put live the home+new-network models · the timing-free home models (no new data); then `make up`; revert `git checkout configs/live.yaml && make up` | P11 |
| `make restore-data` | Download + unpack every dataset release in `configs/results.yaml` → `data/` (fresh machine) | P11 |
| `cd video && npm ci && ./scripts/assets.sh && (cd .. && uv run python video/scripts/extract.py) && ./scripts/audio.sh && npx remotion render CipherPeekDemo out/cipherpeek-demo.mp4 --codec=h264 --crf=17 --audio-bitrate=320k && ./scripts/master.sh` | The ~3-min narrated explainer video (Remotion; numbers read from `results/`, narration + music from ElevenLabs committed as mp3) → `video/out/` (gitignored). See `video/README.md` | P11 |
