# CipherPeek — Progress

> Single source of truth for build status. Claude Code updates it at the end of **every** session (see the CLAUDE.md session protocol).
> Legend: ⬜ not started · 🟡 in progress · ✅ done · ⛔ blocked

## Current status
- **State:** ✅ the core project is complete (phases 0–11). Stretch phases S1–S3 are optional and not started.
- **Next action:** none required. Open item: the GitHub Actions billing hold (below).
- **Kickoff answers (user, 2026-12-14):** the demo network is only reachable at demo time (calibration is built and rehearsed at home; the timing-free model is the no-calibration option); phone hotspot available and testable now (rung A′); demo slot ~5 minutes; display unknown (document projector and laptop-only layouts).
- **Last updated:** 2026-12-19 (finalized: neutral wording, new README, replay screenshots, explainer video updated)
- **Screenshots:** the `docs/screenshots/p6-*` … `p11-*` files named in this log were removed on 2026-12-19 and remain in git history (commit `52872ab`). The committed set is `replay-*` and `results-*`.

## Phase tracker
| Phase | Title | Status | Tag | Completed |
|---|---|---|---|---|
| 0 | Bootstrap & environment | ✅ (CI run deferred) | `phase-00-done` | 2026-12-12 |
| 1 | Encrypted multiplexed tunnel (Mode 0) | ✅ | `phase-01-done` | 2026-12-13 |
| 2 | Observer capture, trace schema, segmenter, threat-model tests | ✅ | `phase-02-done` | 2026-12-13 |
| 3 | Collector + Mode 0 dataset | ✅ | `phase-03-done` | 2026-12-13 |
| 4 | Features, models, Exp 1 + Exp 4 (Mode 0) | ✅ | `phase-04-done` | 2026-12-13 |
| 5 | Live inference (Mode 0 vertical slice) | ✅ | `phase-05-done` | 2026-12-13 |
| 6 | SOC dashboard | ✅ | `phase-06-done` | 2026-12-13 |
| 7 | Shaping engine + Mode 1 + live switching + Exp 2 | ✅ | `phase-07-done` | 2026-12-14 |
| 8 | Mode 2 design + offline simulator + templates | ✅ | `phase-08-done` | 2026-12-14 |
| 9 | Mode 2 live + Exp 3 | ✅ | `phase-09-done` | 2026-12-14 |
| 10 | Evaluation harness + results write-up | ✅ | `phase-10-done` | 2026-12-14 |
| 11 | Demo hardening & delivery | ✅ (11.8 dropped) | `phase-11-done` | 2026-12-19 |
| S1 | Stretch: 1D-CNN (Deep Fingerprinting) | ⬜ | — | — |
| S2 | Stretch: LLM track (Exp 5, self-hosted) | ⬜ | — | — |
| S3 | Stretch: leakage estimates + multi-tab | ⬜ | — | — |

## Pending manual actions (user)
- [ ] **Fix the GitHub Actions billing hold** (`docs/SETUP.md` §3F). GitHub refuses to start CI jobs: "recent account payments have failed or your spending limit needs to be increased". Runs 49006302349 and 49007552551 were never started. Once fixed, tell Claude "billing fixed"; Claude then re-runs CI (`gh run rerun 49007552551` or a new push), confirms it's green with `gh run watch`, and ticks the Phase 0 CI criterion in `docs/BUILD_PLAN.md`. It doesn't block Phase 3: `make lint test` (exactly what CI runs) is green locally. The unit tests open loopback sockets and spawn small Python subprocesses only, so they should run on GitHub's runners too.
- [x] **Sleep prevention for long runs** (`docs/SETUP.md` §3B): done 2026-12-13 with Raycast's Caffeinate. Verified: `caffeinate -dmi` under Raycast Backend asserts `PreventUserIdleSystemSleep` indefinitely. The AC `sleep` setting itself is still 1, which is fine while Raycast keeps caffeinate on. Long jobs also run under `caffeinate -i`.
- [x] **At the start of Phase 3's background run (task 3.9):** charger connected and lid open. Checked 2026-12-13 before launch: `pmset -g batt` → AC Power; `pmset -g assertions` → Raycast's caffeinate active. Phases 7 and 9 did the same check before their long runs (P9: AC Power before each run).
- [x] **Optional cleanup:** the 2-visit P3 smoke run (`data/probe/phase3/20261213T071949Z/`, `data/traces/home-wifi/probe-20261213T071949Z/`) deleted 2026-12-14 (P10, user OK). No index line or doc referenced it; afterwards `data report --mode-tag m0` gave the same data_hash with 0 missing files.
- [x] **Optional cleanup:** `logs/p7-restore/` and `logs/exp2-metrics-run1.json` deleted 2026-12-14 (P10, user OK).
- [x] **Before the cold-start dry run (P11):** Docker Desktop starts at sign-in. Verified 2026-12-15: `AutoStart: true` in `~/Library/Group Containers/group.com.docker/settings-store.json`, and Docker was running 3 min after the restart.
- [x] **11.9 cold-start dry run (P11):** done 2026-12-15 (restart → runbook §2–§3, issues fixed, repeated once; session log).
- [x] **11.8 backup video (P11): dropped 2026-12-19.** The narrated explainer video (`video/`) is fallback rung D instead.
- [x] **Optional cleanup:** the P10 clean-room clone (838 MB) and the P9/P10 scratch copies in the job's temp folder deleted 2026-12-14. `logs/eval-all-*.log` and `logs/clean-room.log` are kept (gitignored run logs).

## Handoff notes for next session
- **From the dry-run session (2026-12-15):**
  - **Stack state:** down. After the video session (2026-12-15) the user stopped the console (:8080) and ran `make down`. The image is built with the dry-run fixes. To run it again: `make up` (starts in Mode 0, baseline RF, live source), then `make console`. `configs/live.yaml` = committed (home models).
  - **What changed in the console (ADR-019 amendment):** a demo visit's truth binds at its new `navigating` stage (segments between launch and navigation are `after`); `stream.close_burst_window_s` 3 → 10 s; Source → Replay of an act playlist switches to that act's model first. The dashboard shows the new stage ("Opening a fresh browser" → "Loading the page"); `make web` was rebuilt.
  - **Dry-run evidence** (gitignored, not results): `logs/dryrun-20261215/` (observer tails, console WS logs, preflight outputs, the site-sweep order) and `logs/preflight/20261214T201314Z-live.json` (cold start) / `…20261214T204803Z-live.json` (repeat).
  - **Live site behaviour to know before a demo** (Known issues): archive.org was UNKNOWN on most live picks tonight (lighter page or a 30 s capped load); ubuntu stays flaky; go was UNKNOWN once. Steer viewers to steadier sites if a pick misses; `make preflight SITE=<id>` checks a favourite in every mode.

- **For the rest of P11 (11.8 video, 11.9 dry run), from this session** (ADR-019, ARCHITECTURE §17.1, DEMO_RUNBOOK final):
  - **Built:** `make preflight` (profiles live/replay/host; ~40 s live, seconds in replay), the Act row + Reset (`configs/demo.yaml`, `POST /api/act`, `POST /api/reset`), act playlists (`make playlists`), `make up-offline`, `make replay-host`, `make calibrate` / `calibrate-apply` / `models-no-timing`, `make restore-data`, `scripts/ladder_offline.sh`, the kiosk rehearsal (`dashboard_screens.py --kiosk`). README + runbook final.
  - **The dry run (11.9) = DEMO_RUNBOOK §2 → §3 from a restarted Mac, nothing else.** Order: Docker Desktop starts at login → `make up` → `make console` (keep open) → `make preflight` (all PASS) → dashboard full screen → Act 1 warm-up + Reset → the §3 script (Act 1, 2a, 2b, 3b, gauges, Results) → Reset. Log each deviation (command, symptom, fix) in the session log; fix the runbook/code; repeat once. Raycast's Caffeinate must be turned back on after a restart for long runs (SETUP §3B); the demo itself doesn't need it.
  - **Acceptance still open:** "`make preflight` all PASS from a cold start" and "dry run completed using only DEMO_RUNBOOK.md" (both after the restart). "Every fallback rung demonstrated once" and "README fresh-machine steps verified" are done (session log).
  - **Stack state at the end of this session:** up, Mode 0, baseline RF, home models (`configs/live.yaml` = committed), the console still running on :8080 from this session (a restart ends it), act playlists in `data/playlists/`.
  - **Calibration data:** env `calib-rehearsal` (336 OK traces, 3 modes × 2 rounds, in `data/` + `data/index.jsonl`, not released; it is not a training dataset). The home models stay live (the rule kept home).
  - **If the demo network misbehaves:** hotspot first; then `make models-no-timing && make up` (verified live this session, then reverted); a full calibration is too slow right before a demo (measured, see Measured results).

- **For P11 (demo hardening & delivery), from P10** (ADR-018, ARCHITECTURE §15):
  - **`make eval`** (= `uv run cipherpeek eval all`, ~4.5 min with the sweep cache, no stack) regenerates every offline result in the order of `configs/results.yaml`, then `results/index.json` and `docs/RESULTS.md`. Commit `results/` and `docs/RESULTS.md` together: `test_results_md.py` fails when RESULTS.md isn't a fresh render of the committed JSON. `make eval` also re-measures inference latency, so RESULTS.md changes on every run.
  - **Adding a results file** (e.g. P11's network calibration or a new rehearsal): add a group to `configs/results.yaml` (`make_eval: false`, `compare: none` for live evidence), or `make test` fails. Live evidence stays "cited as stored".
  - **`docs/RESULTS.md` is generated:** edit `src/cipherpeek/eval/templates/RESULTS.md.j2`, never the .md. Numbers only through the filters (`f`, `pm`, `pct`, `ms`, `n`, `signed`, `h`); the template text may hold no digits (test). Quoted text that isn't a result goes between the `quote_begin` / `quote_end` markers.
  - **README (P11 task):** link `docs/RESULTS.md` for numbers and `docs/POSTER_NOTES.md` for the messages; quote numbers only by reference.
  - **Clean room:** `caffeinate -i uv run cipherpeek eval clean-room [--workdir D]` (~30 min; tree must be clean; keeps the clone in `D/cleanroom-<run_id>`). Re-run it after any change that should not move a result.
  - **Dashboard results view:** cards (`configs/console.yaml`) on top, then "All figures" from `GET /api/results/index` (experiments first). `uv run python scripts/dashboard_screens.py --results` checks every indexed figure is shown (no stack needed; `make web` first).
  - **Releases the clean room restores** are listed in `configs/results.yaml` → `clean_room.releases` (now including `data-parity-m0-home-wifi-20261214`). A new dataset that `make eval` reads must be released and added there.
  - **Citations:** `docs/references.bib` + RESEARCH.md (P10 pass). Re-check the "no venue" preprints (Chameleon, Whisper Leak, Beyond a Single Perspective, NetEcho) before citing them again.
- **For P10 (evaluation harness + write-up), from P9** (ADR-017, ARCHITECTURE §6.6 as built, EXPERIMENTS Exp 3 + §3.4):
  - **Every experiment now has a command:** `cipherpeek eval exp1|exp2|exp3|exp4|latency|parity|live-e2e|baselines|sim-validity|exp3-sim|size-hist` (+ `cipherpeek mode2 sets|build`). `make eval` should chain the offline ones (no stack: exp1, exp2, exp3, exp4, latency, sim-validity, size-hist, baselines; exp3-sim from its cache). The live ones (`live-e2e`, the rehearsals) need the stack and the internet.
  - **Exp 3 LIVE** (`cipherpeek eval exp3`, ~5 min, no stack) reads `configs/experiments.yaml` → `exp3`: the three points' live datasets, m0 for BO, `results/exp3_sim/pareto.json` for the sim gap, and the `overhead` kind lines for the fair TO. Outputs: `results/exp3/{metrics.json, overhead_interleaved.json, pareto_live_vs_sim.png, within_set_vs_chance.png, confusion_<point>.png}`; a point still collecting is listed under `missing`.
  - **The headline Mode 2 finding for the write-up** (numbers in Measured results): set-level leaks by design (1.0); within a set the retrained attacker beats 1/K live, unlike in simulation, because a site's excess over its template (forced cells, tail, cap hits) still shows. The per-site table and feature-group importance in `results/exp3/metrics.json` explain it. Don't claim "near chance inside a set" for the primary point.
  - **Datasets (all released + restore-tested):** `m2-794bb4c0` (primary, 460), `m2-8a00befa` (144, reduced), `m2-3425320e` (144, reduced), the overhead session (`data-overhead-home-wifi-20261214`, one archive per tag). DATASET §9 "Collected datasets".
  - **Models:** `configs/live.yaml` maps `(m2-794bb4c0, aware, rf|xgb)`: `m2-794bb4c0-aware-rf-final-84e9610e` τ 0.3467, `…-rf-early-9cb2472b` τ 0.3467, `…-xgb-final-7753d1b8` τ 0.3431, `…-xgb-early-0ce2ed10` τ 0.3274 (training-fold validation F1 0.57 / 0.40 / 0.56 / 0.39: not test metrics). Retrain with `uv run cipherpeek train --env home-wifi --mode-tag m2-794bb4c0`, then `make up`.
  - **Stack:** `make up` loads every Mode 2 point whose book is in `artifacts/mode2/` (mounted read-only). Books are not backed up; `uv run cipherpeek mode2 build` recreates them deterministically. The tunnel starts in Mode 0 after every `make up`.
  - **Collector:** `collect run --mode-tag m2-<cfg>` selects the point live; `collect overhead` interleaves modes; the outage guard (`outage` in `configs/collector.yaml`) records `offline` attempts that don't count.
  - **Demo:** Act 3 is in DEMO_RUNBOOK (pick python/codeberg/arxiv/archlinux/wikipedia to show within-set confusion). Mode 2 viewer waits are 17.5–21.3 s in the rehearsal; templates of bitbucket/debian/github run ~15–26 s.
- **For P9 (Mode 2 live), from P8** (ADR-007, ARCHITECTURE §6.6, `configs/mode2.yaml`, `configs/mode2_points.yaml`):
  - **What to build:** `policies/mode2.py` on both ends, running `cipherpeek.morph.engine`'s rules live on a 50 ms slot timer per session:
    - every frame becomes a 1426 B cell (DATA split/padded, PAD, CONTROL too);
    - at each slot start write `max(plan[k], forced)` cells for your own direction, FIFO; forced = queued bytes that would exceed the delay budget;
    - after the plan: the regularized tail (`tail.rate_hz`, then pad up to `tail.quantum`);
    - count held time into `*_delay_ms`.
  - **Routing (user decision):**
    - **destination**: the client maps the page load's first OPEN hostname to a site id (`configs/sites.yaml`: url host + final_hosts) → set index (`artifacts/mode2/sets_K<k>.json` / the point's `sets`) → a random template of the set via `Book.pick_in_set(set, nonce)` with a fresh random nonce per load. Send `CONTROL{op:"template", id, session}`; both ends follow the template from slot 0 on their own clock (client: first OPEN sent; exit: first OPEN received).
    - **trie fallback** for hosts not in the table: the global schedule until `decide_ms` (500), then `Book.route(prefix_key(client view), nonce)`. The client view is its own real up events + the real down bytes delivered (`morph.build.client_view`).
  - **Books:** `uv run cipherpeek mode2 build` (deterministic from m0, seconds) → `artifacts/mode2/templates_<config_id>.json`; `morph.build.load_book(path)` rebuilds the trie. Primary `273e37b1` (K3-P2-D500-q1), secondary `78c3e045` (K2-P4-D500-q0.9) and `4611ba0e` (K6-P4-D500-q1). The mode tag should be `m2-<config_id>`. Books carry set indices only; the threat-model scan covers `artifacts/mode2/`. The observer may never import `cipherpeek.morph` (test).
  - **Watch out:**
    - templates are 2.1–25.6 s long and every load that draws one lasts at least that long on the wire (full-template morphing). Viewer waits grow, and a new page load starting during a template is an edge case for 9.2;
    - the dashboard's BO gauge will show large values (simulated BO 6.57 at the primary point);
    - the simulator is open loop, so live TO will be larger than `to_sim` (0.024 at the primary);
    - P9's Exp 3 LIVE compares against `results/exp3_sim/pareto.json` points by name.
  - **Re-running P8 evidence** (no stack needed):
    - `uv run cipherpeek mode2 sets` (~15 s);
    - `uv run cipherpeek eval sim-validity` (~3 min);
    - `caffeinate -i uv run cipherpeek eval exp3-sim` (~35 min fresh; cached points in `artifacts/exp3_sim/` make a re-run take seconds; `--fresh` recomputes; a re-run gave identical JSON apart from created_at/git_sha);
    - `uv run cipherpeek mode2 build`.
- **For P8 (Mode 2 design + offline simulator), from P7** (kept for reference; ARCHITECTURE §6.3–§6.6, ADR-016, EXPERIMENTS §4):
  - **The shaper is ready for Mode 2.** Add `policies/mode2.py` and register it in `policies.build`. Bump nothing in Mode 1.
    - A policy decides `shape(frame) -> wire frames` and the cover traffic (`cover_gap` / `cover_frame` while active).
    - Mode 2 also needs a release queue (delay). That is new code in `Shaper`; count the held time into `DirectionCounters.delay_ms`, which the collector and console already read.
    - Template sync needs a new CONTROL op (`template`) in `cipherpeek.tunnel.control` (strict pydantic union; unknown ops are protocol errors).
  - **Config id = sha256({algo, params})[:8]** (`policies.config_id`). Give Mode 2 its own `ALGO` and `shaping.mode2` section. Operating points (P8 `configs/mode2_points.yaml`) each get their own tag.
  - **Simulator validity (EXPERIMENTS §4)** compares a simulated Mode 1 with live Mode 1. Live Mode 1 is in the m1 dataset (`m1-62992b9a`, 460 traces) and Exp 2.
    - The simulator must reproduce Mode 1's rules: pad each frame to 512/1024/1426 (+22 B on the wire); split DATA above 1416 B payload; Poisson PAD frames of a random bucket at 20/s per direction while active (OPEN/OPEN_OK or DATA with payload within 500 ms).
    - It works on packets, not frames: one m0 packet is not one frame (Mode 0 frames up to 16 KB are split by TCP). State that approximation in the simulator.
  - **Mode 2 look-alike groups** come from `configs/sites.yaml` `group_hint` (lang, distro, code, reference).
  - **The dashboard needs no change for Act 3:**
    - the Mode 2 button enables from `supported_modes`;
    - Defense-aware maps to the client's exact `mode_tag`;
    - a mode switch moves an active aware attacker to the new mode's model (or to the baseline);
    - after-load segments are tagged (ADR-016 item 11).
  - **Run it:** `make up`, `make web`, `uv run cipherpeek console serve` → http://127.0.0.1:8080. Act 2 rehearsal: `uv run python scripts/dashboard_screens.py --act2 github,python`.
  - **Dataset m1-62992b9a / home-wifi:**
    - 460 OK = 12 × 5 × 6 + 20 × 5 × 1, data_hash `2f4b377a…` (`results/dataset/report_m1-62992b9a.json`);
    - release `data-m1-62992b9a-home-wifi-20261213` (restore tested);
    - defense config in `data/defense_configs/62992b9a.json`.
  - **Models:** `configs/live.yaml` now also maps `(m1-62992b9a, aware, rf|xgb)`:
    - `m1-62992b9a-aware-rf-final-6f95cd93` τ 0.6733, `…-rf-early-57964f8f` τ 0.2415;
    - `m1-62992b9a-aware-xgb-final-4c9d40dc` τ 0.7405, `…-xgb-early-a991dcc9` τ 0.2603;
    - they retrain with the same ids: `uv run cipherpeek train --env home-wifi --mode-tag m1-62992b9a`, then `make up`.
  - **The tunnel starts in Mode 0 after every `make up`/restart.** A `collect run` with an `m1-…` tag switches it itself; the integration tests put it back to Mode 0.
- **For P7 (Mode 1, live switching), from P6** (kept for reference; ARCHITECTURE §14, ADR-015): BO = client counter deltas around a visit; TO vs `results/baselines/page_load_m0.json`; demo visits on one worker thread (`console.visits`); truth binding is operator-side (`tests/threat_model/test_console_label_free.py`).
- **For P6 (the console), from P5** (kept for reference; ARCHITECTURE §10 is the observer contract):
  - One WebSocket (`ws://127.0.0.1:7002/ws/events`), every message tagged `source` (`live` | `replay`). Replay times are virtual.
  - Early predictions are provisional (live e2e: 3 of 12 early unknown vs 1 of 12 final).
  - Live default RF; measured live latency p95 ≈ 28–64 ms (`results/perf/live_latency.json`).
- **Stack notes from P5:**
  - `make down` also removes the test `origin`; `make up` doesn't start it. Use `make test-int` (it starts the `test` profile) before integration tests.
  - After any code or config change, `make up` rebuilds the image the observer runs.
  - Headed visits (`demo visit`, `eval live-e2e`, headed parity rounds) open real Chromium windows on the Mac's screen.
  - `PYTHONUNBUFFERED=1` when redirecting `observer tail` to a file.
- **Re-running P5 evidence:**
  - `uv run cipherpeek eval parity` (instant, from the stored parity-m0 traces);
  - `uv run cipherpeek eval live-e2e --env home-wifi` (~3 min, live, headed; numbers vary run to run);
  - host-only replay: `make down`, then `uv run cipherpeek observer serve --source replay --playlist data/playlists/p5-host-replay.json --speed 2` + `uv run cipherpeek observer tail`;
  - the parity data itself: `caffeinate -i ./scripts/collect_parity.sh` (~18 min; resumable, and a re-run with everything OK does nothing).
- **Models** (ARCHITECTURE §12–§13, ADR-013; used live since P5):
  - `configs/live.yaml` maps `(m0, baseline, rf|xgb)` → `final` + `early` model ids in `artifacts/models/`.
  - Load with `cipherpeek.models.registry.load(model_id, segmenter_version)`, passing the **running** segmenter's version (`observer.segmenter.segmenter_version(cfg)`). It refuses feature/segmenter mismatches.
  - Read from `meta.json`: τ at `open_world.threshold`, the early model's n at `truncate_n` (50), and the class order at `classes` (open world, includes `unmonitored`).
  - Prediction path: segment → `to_trace` → `tabular.extract` (early: `tabular.truncate(trace, n)` first) → `model.predict_proba(x[None, :])` → `models.metrics.ow_decision(proba, classes.index("unmonitored"))` → unknown if score < τ (or −∞), else top-3 over the monitored classes.
  - Live default chosen in P5: RF (ADR-014). Offline extract + predict p50: RF final 10.14 ms, XGB final 0.33 ms (`results/perf/inference_latency.json`).
  - **Docker:** the observer mounts `artifacts/` read-only and loads the models at start-up (`curl -s 127.0.0.1:7002/models`). `configs/` (incl. `live.yaml`) is baked into the image, so run `make up` (rebuild) after any `cipherpeek train`.
  - `cipherpeek models check` = the same load the observer will do, from the host.
- **Re-running P4 evidence** (≈3 min total, no stack needed):
  - `uv run cipherpeek train --env home-wifi --mode-tag m0` reproduces the same model ids;
  - then `uv run cipherpeek eval exp1`, `… eval exp4`, `… eval latency`.
  - Exp 1/Exp 4 JSON reproduce exactly except `created_at`/`git_sha`.
- **Training-time numbers printed by `train`** (validation F1 at τ) come from the same folds τ was chosen on. They are not test metrics; quote Exp 4 instead.
- **Dataset: m0 / home-wifi** (DATASET.md §7 and "Collected datasets"):
  - 560 OK traces = 12 monitored × 5 rounds (`r01`–`r05`) × 6 + 20 unmonitored × 5 × 2. Selector: `data/index.jsonl` lines with `mode_tag == "m0"`, `env == "home-wifi"`, `status == "ok"`. The trace file is `data/traces/<env>/<mode_tag>/<round_id>/<trace_id>.parquet` (`cipherpeek.common.tracestore.trace_path`, `read_trace`).
  - Labels: `site_id` (+ `kind`). Every monitored site has exactly 6 OK traces in every round, so LORO folds are balanced. Open world: 20 unmonitored sites → 5 site-disjoint groups of 4 (EXPERIMENTS §2.3).
  - `data_hash` `54f5a23c752d9b2e3b263af649eb5766b8b7b77730bacfe2836346e9ab05627c` (`results/dataset/report_m0.json`; recompute with `uv run cipherpeek data report --mode-tag m0`).
  - **Import boundary:** `features`/`models` may **not** import `cipherpeek.collector`. Since P4 they read the index through `cipherpeek.common.index`, which `capture`/`features`/`observer` may not import (`tests/threat_model/test_import_boundaries.py`). Never weaken the test.
  - Restore elsewhere: `gh release download data-m0-home-wifi-20261213 -D data/archives && uv run cipherpeek data unpack data/archives/cipherpeek-data-m0-home-wifi-20261213.tar.zst` (DATASET §9; tested).
  - `configs/sites.yaml` (approved) holds `group_hint` for the Mode 2 look-alike groups (lang, distro, code, reference; P8).
- **Site notes:**
  - ubuntu's server stalls intermittently: 26.8 % of its attempts were quarantined, and its OK traces are the longest monitored ones (p50 12.92 s). A viewer picking it live may see a slower or split trace (Known issues).
  - archlinux traces are tiny (56–66 packets).
  - bbc (unmonitored) is the longest (p50 16.76 s).
  - One OK trace hit a cap (`flags_on_ok_traces`).
- **Collector (P3, ARCHITECTURE §11; commands in CLAUDE.md):**
  - **One browser launcher:** `cipherpeek.collector.browser.Launcher`. The P5 demo launcher (`collector.demo`) uses it headed through `open_session(…, headless=False)`. P6 must use the same path, or the UA and flags will differ from training.
  - **Nothing else may use the tunnel during a collection:** no other browser on :1080, no `make test-int`, no probe or leak check.
  - **Long runs:** `caffeinate -i ./scripts/collect_resilient.sh <collect run args> > logs/collect-<tag>.log 2>&1`. The run is resumable (the index is its state). Exit 2 means slots exhausted or a site blocked: diagnose, then `--retry-exhausted`.
  - **Diagnosing a slow site** (terminal only): load it with the launcher and print per-request timings. The P3 one-off script lived in the scratchpad and wasn't kept; `--show-hosts` on the leak check is the saved equivalent for non-page requests.
- **Other data in `data/` (not datasets):**
  - `pilot-m0` (9 traces, `results/phase3/pilot/`);
  - `parity-m0` (P5 parity check: 72 OK traces, `kind: parity`, `results/phase5/parity_check.json`; never trained on);
  - `data/playlists/` (`smoke.json`, `p5-host-replay.json`: label-free replay playlists from P5);
  - `probe-20261213T072105Z` / `data/probe/phase3/20261213T072105Z/` (main probe) and the code-spares probe run;
  - the 2-visit smoke run (see Pending manual actions);
  - `data/probe/phase2/` (P2 probe).
- **Re-running P3 evidence:**
  - `uv run cipherpeek collect probe --env home-wifi` (~30 min) or `--summarise data/probe/phase3/<run_id>` (instant);
  - `uv run cipherpeek collect leakcheck` (~6 min, nothing else on the tunnel);
  - `uv run cipherpeek data report --mode-tag m0`;
  - `uv run cipherpeek data pack --mode-tag m0 --env home-wifi`.
- **Repo:** https://github.com/arunishrajput/cipherpeek (private), branch `main`, tags `phase-00-done` … `phase-03-done`, release `data-m0-home-wifi-20261213` (dataset; its git tag is created by the release). Commits go directly on `main`.
- **Stack:** `make up` builds the image (cached) and starts `client`, `exit` and `observer`. It returns once all three are healthy: the tunnel is up and the observer's capture is running.
  - `make test-int` also starts the `origin` (compose profile `test`); the origin now has the network alias `cpk-marker-h7q2x9.test` (used by the hostname test).
  - The image contains the package **and `configs/`**, so after any code *or config* change, run `make up` again (it rebuilds) before integration or live tests.
  - The observer shares the client's netns: recreate it whenever `client` is recreated (`make up` does).
- **Certs:** `make certs` → `certs/exit.{crt,key,fingerprint}` (gitignored), mounted read-only as single files.
- **Observer API:** ARCHITECTURE §10. `cipherpeek.collector.apis` is the working client: confirmed idle wait, arm/poll recording, counter snapshots.
- **Re-running the Phase 2 evidence:**
  - `uv run python scripts/segmentation_probe.py` (~8 min, needs internet; restarts the observer so its lag max covers the run). Raw data goes to `data/probe/phase2/<run_id>/`, and `--analyze <dir>` redoes only the analysis. The P2 run is `20261213T060432Z`; `20261213T055752Z` is a 2-visit smoke run, ignore it.
  - `uv run python scripts/capture_latency.py` (~1 min, test stack).
- **Tests:**
  - unit + static threat-model (`make test`): 388 (P5 added 37: observer inference/replay/tail/API, demo, parity + e2e logic, collector parity lines, `test_replay_label_free.py`);
  - integration (`make test-int`): 19 = P1's 10 + `test_observer.py` (2) + `test_capture_filter.py` (3) + `test_hostname_never_observed.py` (1) + P5's `test_live_inference.py` (3);
  - live: 1 (`browser_smoke`). P5's live checks are the `eval live-e2e` / parity commands, not pytest.
  - Threat-model integration tests live in `tests/threat_model/` with `pytestmark = integration`; their conftest reuses `tests/integration/stackutil.py`.
- **Toolchain:** unchanged. No new dependencies in P3 (zstd for archives comes from pyarrow).
- Earlier planning decisions still stand: single-Mac topology (ADR-002), Claude proposes sites in P3 for the user to approve, LLM track = stretch S2 self-hosted.

## Measured results
- **P11 cold-start dry run** (2026-12-15; operational evidence in gitignored logs, not results: `logs/dryrun-20261215/`, `logs/preflight/`):
  - **Cold start:** Mac restarted 01:37 IST, Docker auto-started; `make up` 17.95 s (cached, no rebuild); `make preflight` PASS 15/15 in 41 s (python ✓ in Modes 0 and 1, python → codeberg in Mode 2, within its set); `logs/preflight/20261214T201314Z-live.json`.
  - **Repeat (after the fixes, `make down` first):** `make up` 10.93 s; preflight PASS 15/15 in 35 s (python ✓ in all three modes); `logs/preflight/20261214T204803Z-live.json`.
  - **Run 2 picks (user, runbook only):** Act 1 python ✓, rust ✓, mozilla (background) UNKNOWN; Act 2a ubuntu and github UNKNOWN; Act 2b github ✓; Act 3a python UNKNOWN; Act 3b python → codeberg (31/36/33 % inside its set), github ✓; Reset → Mode 0. Every after-load segment tagged `after`; none took the verdict panel.
  - **Mode 0 site sweep** (one console pick per monitored site, run 1): python, rust, debian, archlinux, github, codeberg, bitbucket, wikipedia, arxiv ✓; go UNKNOWN (go 51 %, τ 0.64), ubuntu UNKNOWN, archive UNKNOWN. archive alone, Claude's 7 picks: 5 UNKNOWN (275–700 packets; m0 training 1075–1110), 2 ✓ (1011 and 1084 packets, long loads of ~18 s and the 30 s cap). The user's run-1 archive-like load (135 packets) was UNKNOWN too.
  - **Replay:** Source → Replay `act1` while Act 2b was on now meets m0/baseline: github, python, wikipedia ✓ (run 1: all UNKNOWN). Act 2a replay: 3 of 3 UNKNOWN; Act 2b replay: github ✓, python UNKNOWN, wikipedia ✓ (deterministic).
- **P11 calibration rehearsal** (`results/calibration/calib-rehearsal.json`, LIVE, git `b15d66a`; RESULTS.md "Calibration rehearsal"): env `calib-rehearsal` = the same phone hotspot one day after training; per demo mode 2 rounds × 3 visits × 12 sites + 1 visit × 20 background sites; round r02 held out (36 monitored traces per mode). Correct final verdicts at each model's own τ:

  | mode | home | home, no timing | home + r01 | collection | through the tunnel |
  |---|---|---|---|---|---|
  | `m0` | 1.000 | 1.000 | 1.000 | 28.5 min (127 attempts) | 217.3 MB |
  | `m1-62992b9a` | 1.000 | 0.972 | 1.000 | 29.5 min (118) | 250.4 MB |
  | `m2-794bb4c0` | 0.583 | 0.667 | 0.556 | 42.4 min (114) | 1255.9 MB |

  Pooled: home 0.861, no timing 0.880, calibrated 0.852 of 108 → recommendation **home** (rule: a change must gain ≥ `fit.min_gain` 0.05). Total 359 attempts, 100.5 min, 1724 MB; fit 39 s. Mode 2's "correct" is the attacker's site-level hit rate under the defense (within-set confusion is the point).
- **P11 kiosk rehearsal** (`results/phase11/kiosk_rehearsal.json`, LIVE, `docs/screenshots/p11-kiosk-*`): every act via the Act row, github + python each: act applied 0.05–0.68 s after the click; finals 5.42–7.94 s after the pick in Modes 0/1, 10.14–21.22 s in Mode 2; verdicts 1 ✓✓, 2a UNKNOWN ×2, 2b ✓✓, 3a UNKNOWN ×2, 3b github ✓ / python → arxiv (within its set); after Reset: Mode 0, baseline, no visit, 0 recent loads, Act 1 highlighted; 0 browser console errors. Small n: rehearsal evidence.
- **P11 preflight** (health checks, `logs/preflight/*.json`, gitignored; not results): live PASS 15/15 in 40–44 s (one demo visit per mode: python ✓ in Modes 0/1; Mode 2 within-set confusions); replay PASS 11/11 and host PASS 8/8 in seconds; with Wi-Fi off: live FAIL at `egress` with loads skipped (correct), `make up` rc 2, `make up-offline` + replay PASS, host PASS (`logs/ladder-offline-20261214T175159Z.log`); timing-free models live: FAIL `models` before `make up` (stale image detected), PASS 15/15 after.
- **P10 clean-room check** (`results/repro/clean_room.json`, git `b9c0039` wrote it; source commit `b8bc443`, pushed): a `git clone --no-local` of HEAD, `make setup`, the 7 releases in `configs/results.yaml` restored (9 archives, sha256-verified), `make eval` from scratch: models trained for m0 / m1-62992b9a / m2-794bb4c0 (same ids as registered), SIMULATED sweep recomputed (cache 0 → 75 points).
  - **24 of 24** compared files reproduced exactly (canonical JSON without `created_at` / `git_sha`, plus `configs/mode2_points.yaml` and `configs/live.yaml` byte for byte); `results/perf/inference_latency.json` re-measured on the same inputs; **35 of 35** figures byte-identical (informational).
  - Whole check 1817.8 s; `make eval` from scratch 1705.1 s, of which the SIMULATED sweep 1370.9 s.
- **P10 `make eval`** (`results/repro/eval_runtime.json`, git `41c9df7`, Darwin arm64, sweep cached 75 → 75): 16 steps in 266.4 s; the regenerated results matched the committed ones (24/24 canonical JSON) before they were committed (`15c6ced`).
- **P10 results view** (`docs/screenshots/p10-results-*`, `scripts/dashboard_screens.py --results`): 39 of 39 figures listed in `results/index.json` shown and loaded, 0 browser console errors. The index lists 79 files in 29 groups; 57 are regenerated by `make eval`.
- **P9 Exp 3 LIVE** (`results/exp3/metrics.json` + `pareto_live_vs_sim.png`, `within_set_vs_chance.png`, `confusion_<point>.png`; label LIVE; git `30b2395`; m0 reference data_hash `af6d29b5…`). Retrained attacker (RF + XGB nested LORO, the stronger reported), closed world, 12 monitored sites; mean ± std over folds:

  | point | data | attacker | top-1 | within-set vs 1/K | set-level | BO vs m0 | SIMULATED top-1 / BO | gap top-1 / BO |
  |---|---|---|---|---|---|---|---|---|
  | K3-P2-D500-q1 (primary) | `m2-794bb4c0`, 360, 5 rounds, data_hash `5b626b7b…` | RF | 0.5556 ± 0.0687 | 0.5556 vs 0.3333 | 1.0000 | 6.8234 | 0.3333 / 6.5698 | +0.2222 / +0.2535 |
  | K2-P4-D500-q0.9 (reduced) | `m2-8a00befa`, 144, 3 rounds, `490ef573…` | RF | 0.8750 ± 0.0361 | 0.8819 vs 0.5000 | 0.9931 | 3.0694 | 0.6972 / 2.3882 | +0.1778 / +0.6812 |
  | K6-P4-D500-q1 (reduced) | `m2-3425320e`, 144, 3 rounds, `34be21b8…` | XGB | 0.3333 ± 0.0955 | 0.3333 vs 0.1667 | 1.0000 | 15.9415 | 0.1611 / 14.6408 | +0.1722 / +1.3008 |

  - Primary, per site within-set accuracy (pooled): codeberg 0.267, archlinux 0.367, arxiv 0.367, python 0.400, wikipedia 0.400, archive 0.500, rust 0.533, go 0.567, debian 0.667, github 0.833, ubuntu 0.833, bitbucket 0.933. High values go with excess over the template: bitbucket forced 1.69 % / tail 1.96 % of its cells / cap hits 67 % of loads; ubuntu tail 3.49 %; github cap hits 33 %.
  - Feature-group importance (primary, RF): timing 0.361, cumul 0.190, bursts 0.153, ordering 0.128, bytes 0.063, counts 0.059, early 0.047, sizes 0.0.
  - What Mode 2 did (primary, 360 visits, both ends): routed to its own set 1.0; forced cells 0.53 %, tail 0.94 %; cap hits 12.8 % of visits; mean hold 67.1 ms per held frame; max hold 510.5 ms (budget 500 ms; ~10 ms over when the event loop woke late). K2: forced 4.86 %, tail 10.78 %, mean hold 125.5 ms, max 510.7 ms. K6: forced 0.68 %, tail 2.10 %, mean hold 77.7 ms, max 509.0 ms.
  - TO from the main datasets (drift-mixed, secondary): page load primary +0.6099, K2 +0.9217, K6 +0.7676 (mean over sites).
  - Reference: Exp 2 (LIVE) retrained top-1 on Mode 1 0.9889 (RF) at BO 0.48.
- **P9 interleaved TO** (`results/exp3/overhead_interleaved.json`, LIVE, git `30b2395`, data_hash `1c7b8e0f…`, 322 OK visits collected 2026-12-14 13:45–15:35 UTC: m0 108, m1 106, m2 108). Each mode vs Mode 0 of the same session, mean (median) over 12 sites:
  - Mode 1 `m1-62992b9a`: page load −0.0078 (−0.0416); on-wire duration +0.2648 (+0.0958); trace bytes +0.5572 (+0.3100);
  - Mode 2 primary `m2-794bb4c0`: page load **+0.5406** (+0.5334); on-wire duration +2.9796 (+2.6140); trace bytes +7.4917 (+6.2730).
- **P9 Mode 2 datasets** (label LIVE, all released + restore-tested; DATASET §9):
  - `m2-794bb4c0` (`results/dataset/report_m2-794bb4c0.json`): 460/460 slots OK in 741 attempts (nav_error 275, of which 271 an internet outage; cut_before_load 6); criteria met; 62 OK traces flagged `cap_hit`; data_hash `f114f947…`.
  - `m2-8a00befa` (`report_m2-8a00befa.json`): 144/144 in 149 attempts; data_hash `490ef573…`. `m2-3425320e` (`report_m2-3425320e.json`): 144/144 in 150 attempts; 16 `cap_hit`; data_hash `34be21b8…`. (The reports' "criteria met: False" is only the unmonitored criterion; the reduced points are monitored-only by plan.)
- **P9 Act 1→2→3 rehearsal** (`results/phase9/act3_rehearsal.json`, LIVE, git `e6237d4`, one sitting from the dashboard, nothing restarted, 0 browser console errors, screenshots `docs/screenshots/p9-*`). Small n: rehearsal evidence, not an accuracy metric:

  | act | attacker | github | python |
  |---|---|---|---|
  | 1 (m0) | baseline | github 93 % ✓ (7.96 s) | python 64 % ✓ (8.31 s) |
  | 2a (m1) | baseline | UNKNOWN | UNKNOWN |
  | 2b (m1) | aware | github 98 % ✓ | UNKNOWN |
  | 3a (m2) | baseline | UNKNOWN | UNKNOWN |
  | 3b (m2) | aware | UNKNOWN | codeberg 40 % (top-3 = python's set: codeberg 39.7 %, arxiv 34.0 %, python 26.3 %) |

  - Mode 2 click → final 17.52–21.27 s; BO gauge +584.0 % to +886.5 %; mean hold 28–271 ms per frame.
- **P9 pilot** (`pilot-m2-794bb4c0`, 4 visits, not a dataset): 4/4 OK, every packet 1448 B.
- **P8 Exp 3 SIMULATED sweep** (`results/exp3_sim/pareto.json` + `pareto.png`, label **SIMULATED**, git `9493958`, m0 monitored data_hash `af6d29b5…`, 360 traces, feature `1-76cb6a8f`). Protocol: every m0 trace is shaped by a Mode 2 book built without its own round. Routing is by destination. The attacker is retrained (nested LORO); the stronger of RF/XGB counts. 72 grid points (K 2/3/4/6 × P 1/2/4 × D 100/250/500 ms × coverage 0.9/1.0) + 3 ablations; 13 points on the front. Operating points (`configs/mode2_points.yaml`):

  | point | role | top-1 (12 sites) | within-set vs 1/K | set-level | BO | TO (open loop) | forced cells |
  |---|---|---|---|---|---|---|---|
  | K3-P2-D500-q1 | knee, **primary** (user) | 0.333 ± 0.029 | 0.333 vs 0.333 | 1.000 | 6.57 | 0.024 | 0.2 % |
  | K2-P4-D500-q0.9 | lowest BO | 0.697 ± 0.028 | 0.697 vs 0.500 | 1.000 | 2.39 | 0.049 | 2.6 % |
  | K6-P4-D500-q1 | most private ≤ 500 ms | 0.161 ± 0.046 | 0.161 vs 0.167 | 1.000 | 14.64 | 0.012 | 0.2 % |

  - Ablations at K3-P2-D250-q1:
    - every load routed by the prefix trie: top-1 0.436 at BO 25.66, with 34.4 % of traces routed to their own set;
    - the same with a 1000 ms decision: 0.344 at 30.71;
    - coverage 0.75: 0.875 at 1.47.
  - Reference, LIVE (Exp 2): the retrained attacker's top-1 on Mode 1 is 0.9889 (RF) at BO 0.48.
- **P8 simulator validity** (`results/exp3_sim/sim_validity.json`, **SIMULATED** vs LIVE Mode 1 `m1-62992b9a`, git `9493958`). Simulated Mode 1 on the m0 traces vs the live Mode 1 dataset, same attackers:
  - retrained top-1, RF 0.9944 ± 0.0124 sim vs 0.9889 ± 0.0152 live; XGB 0.9694 ± 0.0410 vs 0.9750 ± 0.0228;
  - not retrained: RF 0.5556 vs 0.5278, XGB 0.1583 vs 0.1583;
  - trained on sim, tested on live, pooled: 0.9833 (both algos);
  - BO total 0.5080 sim vs 0.4797 live (up 7.2368 vs 6.7935, down 0.2780 vs 0.2780), packets +0.4594 vs +0.4217.
- **P8 anonymity sets** (`results/exp3_sim/sets.json`, SIMULATED cost model, git `9493958`). Mean relative padding of one coverage-1.0 template per set at D 250 ms (not a sweep result):
  - K2 8.083, K3 10.887 (`group_hint` grouping: 44.060), K4 16.271, K6 29.007;
  - every K picks the same partition on leave-one-round-out data;
  - K3 sets: {archive, go, ubuntu}, {archlinux, rust, wikipedia}, {arxiv, codeberg, python}, {bitbucket, debian, github}.
- **P7 Exp 2, Mode 1 vs a retrained attacker** (`results/exp2/metrics.json`, LIVE, git `1e01b15` plus the uncommitted plot-label fix of `7369552` (a re-run gave identical JSON apart from created_at/git_sha), data m0 `54f5a23c…` + m1-62992b9a `2f4b377a…`, 360 + 360 monitored traces, 12 sites). Closed-world top-1, mean ± std (LORO folds; Mode 1 rounds for zero-shot):

  | algo | Mode 0, trained on m0 (LORO) | Mode 1, not retrained (zero-shot) | Mode 1, retrained (aware LORO) | drop | rebound |
  |---|---|---|---|---|---|
  | RF | 1.0000 ± 0.0000 | 0.5278 ± 0.0295 | 0.9889 ± 0.0152 | 0.4722 | 0.4611 |
  | XGB | 0.9944 ± 0.0124 | 0.1583 ± 0.0158 | 0.9750 ± 0.0228 | 0.8361 | 0.8167 |

  - Shuffled-label control on the aware folds: RF 0.0833 ± 0.0659, XGB 0.0750 ± 0.0211 (chance 0.0833).
  - Zero-shot pooled top-3: RF 0.8222, XGB 0.4139. XGB zero-shot named rust for 83.1 % of Mode 1 traces.
  - Importance shift (group share m0 → m1): the "early" group RF 0.058 → 0.0, XGB 0.086 → 0.006; cumul RF 0.422 → 0.464, XGB 0.077 → 0.270 (`importance_shift.png`, `feature_importance_<algo>.json`).
- **P7 Mode 1 overhead** (`results/exp2/overhead_m1.json`, LIVE, per-site medians m1 vs m0, 12 monitored sites). Mean (median) over sites:
  - BO total 0.4797 (0.3282); up 6.7935 (3.3281); down 0.2780 (0.1975); packets +0.4217 (0.2768);
  - framing BO (the live gauge's quantity) 0.4634 (0.2944);
  - TO page load −0.0571 (−0.0505); TO on-wire duration +0.1784 (+0.1213);
  - max shaping delay over 360 visits 0.0 ms.
  - **Caveat:** m0 was collected 08:23–10:25 UTC and m1 17:40–19:24 UTC, so TO mixes drift with the defense's cost (Mode 1 adds no delay). The fair TO is the P9 `overhead` dataset.
- **P7 Mode 1 packet sizes** (`results/phase7/mode1_size_hist.{json,png}`, LIVE, git `4ec46a8`): Mode 1 packets on a bucket size (bucket + 22 B):
  - up 89 290 of 89 300; down 634 594 of 634 689;
  - distinct lengths m0 → m1: up 1111 → 8, down 1448 → 18.
  - Off-bucket lengths (e.g. 644, 132) are TCP merging queued records (ADR-016).
- **P7 Mode 1 dataset** (`results/dataset/report_m1-62992b9a.json`, label LIVE, git `16ceb4b`, data_hash `2f4b377a…`):
  - 460/460 slots OK in 472 attempts; quarantined: cut_before_load 8, nav_error 3, late_start 1;
  - 2 OK traces hit a cap; 723 989 packets in OK traces;
  - criteria met: 12/12 monitored ≥ 30 and in every round, 20/20 unmonitored in every round; integrity clean.
- **P7 Act 2 rehearsal** (`results/phase7/act2_rehearsal.json`, LIVE, git `8810ab9`, 4 dashboard visits, RF, nothing restarted). Small n: rehearsal evidence, not an accuracy metric:

  | phase | site | final guess | vs truth | click → final | BO (gauge) |
  |---|---|---|---|---|---|
  | 2a baseline (m0) | github | UNKNOWN | missed | 7.91 s | 0.0786 |
  | 2a baseline (m0) | python | UNKNOWN | missed | 6.37 s | 0.2324 |
  | 2b aware (m1-62992b9a) | github | github 79 % | match | 9.02 s | 0.0928 |
  | 2b aware (m1-62992b9a) | python | python 93 % | match | 5.58 s | 0.1943 |

  - Shaping delay 0 ms on every visit; 0 browser console errors.
  - The first rehearsal run (outputs overwritten, not kept) revealed the after-load segment issue fixed in `8810ab9`; this run is the one cited.
- **P7 Mode 0 regression** (`results/phase7/mode0_regression.json`, LIVE): same test-origin workload before (2 runs) and after the shaper refactor; KS(post, pre) ≤ max(0.05, 2 × KS(pre-a, pre-b)) per direction, fixed before the post capture.
  - up 0.0044 / 0.0 (limit 0.05); down 0.0293 / 0.0439 (limit 0.05) → **pass**.
  - The down difference is the share of 478 B record tails (16 KB records split by TCP), which depends on write timing.
- **P6 Act 1 rehearsal** (`results/phase6/act1_rehearsal.json`, LIVE, git `78101af`, 3 visits started by clicking the dashboard's site picker, RF m0 baseline). Small n: rehearsal evidence, not an accuracy metric:

  | site | final guess | vs truth | click → early | click → final | page load |
  |---|---|---|---|---|---|
  | github | github 93% | match | 2.1 s | 11.88 s | 2812 ms |
  | rust | rust 77% | match | 4.16 s | 7.35 s | 3488 ms |
  | debian | debian 65% | match | 6.76 s | 13.39 s | 11061 ms |

  - Browser console errors during the run: 0. Times are read from the dashboard DOM, polled every 0.15 s.
- **P6 live TO reference** (`results/baselines/page_load_m0.json`, LIVE, git `a8706ee`, data_hash `54f5a23c…` = the m0 dataset's): median Navigation Timing page load per site over 560 OK m0 traces, 32 sites (with n, p25, p75).
- **P6 dashboard states:** screenshots in `docs/screenshots/p6-*.png` (idle, live load, final, unknown, replay, disconnected, results at 1920×1080 and most at 1366×768; host-only replay; the Act 1 visits). `scripts/dashboard_screens.py` reported no browser console errors or warnings.
  - The UNKNOWN shot is a visit to w3c (a background site): final UNKNOWN, ground truth "correct: not a monitored site".
- **P5 live end to end** (`results/phase5/live_e2e_m0.json`, LIVE, git `39db18f`, 12 headed demo-launcher visits, one per monitored site, RF m0 baseline, Chromium 160.0.8195.19). Small n, so counts:
  - final 11 of 12 correct at τ, 1 unknown (rust: top guess go, p 0.16), 0 wrong site, truth in the top-3 12 of 12;
  - early 9 of 12 correct, 3 unknown, 0 wrong site;
  - 0 extra kept segments after a load.
- **P5 live inference latency** (`results/perf/live_latency.json`, same run; observer in the Docker Desktop VM, Linux aarch64, 12 CPUs). `latency_ms` = trigger → prediction handed to the WebSocket, target < 100 ms (NFR-1):

  | stage | n | p50 | p95 | max |
  |---|---|---|---|---|
  | early | 12 | 22.57 ms | 27.79 ms | 27.92 ms |
  | final | 12 | 28.90 ms | 63.94 ms | 106.11 ms |
  | all | 24 | 27.11 ms | 29.41 ms | 106.11 ms |

  - p95 is within the target for both stages. One final (bitbucket, 5271 packets) exceeded it (106.11 ms); the note and fix plan are in ADR-014.
  - Cutoff lag (separate, by design): p50 311.4 ms, p95 355.8 ms, max 357.0 ms.
- **P5 parity check** (`results/phase5/parity_check.json`, LIVE, git `3da6750`, data_hash `9f446d98…`, 72 OK traces = 12 sites × 6 rounds, H L L H H L, collected 12:49–13:07 UTC). Correct at τ (unknown, wrong site), headed vs headless control, n 36 each:

  | model | headed | headless |
  |---|---|---|
  | RF final | 34 (2, 0) | 36 (0, 0) |
  | RF early | 33 (3, 0) | 33 (3, 0) |
  | XGB final | 34 (2, 0) | 35 (1, 0) |
  | XGB early | 35 (1, 0) | 34 (2, 0) |

  - Flag rule (RF final, pre-registered `flag_drop` 0.10): drop 0.0556 → **not flagged** (ADR-011 outcome).
  - Headed RF final misses: arxiv 1, ubuntu 1 (both unknown).
  - Headed / headless traffic median ratios 0.94–1.07 on every site except ubuntu upstream bytes (0.47; ubuntu's upstream is bimodal in m0 too).
  - Attempts: headed 36/39 OK, headless 36/38.
- **P4 Exp 1, closed world** (`results/exp1/metrics.json`, label LIVE, git `d4191c1`, data_hash `af6d29b5…`, 360 monitored traces, 12 sites, feature `1-76cb6a8f`, segmenter `1-9fc426e9`). Nested LORO, 5 folds; mean ± sample std over folds:

  | algo / variant | top-1 | top-3 | macro-F1 |
  |---|---|---|---|
  | RF full | 1.0000 ± 0.0000 | 1.0000 ± 0.0000 | 1.0000 ± 0.0000 |
  | RF no_timing | 1.0000 ± 0.0000 | 1.0000 ± 0.0000 | 1.0000 ± 0.0000 |
  | RF early (n 50) | 0.9972 ± 0.0062 | 1.0000 ± 0.0000 | 0.9972 ± 0.0063 |
  | XGB full | 0.9944 ± 0.0124 | 0.9972 ± 0.0062 | 0.9943 ± 0.0128 |
  | XGB no_timing | 0.9944 ± 0.0124 | 1.0000 ± 0.0000 | 0.9943 ± 0.0128 |
  | XGB early (n 50) | 0.9778 ± 0.0232 | 0.9944 ± 0.0076 | 0.9773 ± 0.0240 |

  - Shuffled-label control (`controls.shuffled_labels`): RF 0.0889 ± 0.0497, XGB 0.0944 ± 0.0301 vs chance 0.0833.
  - Importance share per group (`feature_importance_<algo>.json`): RF cumul 0.422, bytes 0.153, bursts 0.125; XGB timing 0.17, sizes 0.165, bursts 0.152 (group share grows with group size).
- **P4 Exp 4, open world** (`results/exp4/metrics.json`, LIVE, git `5d6b1f0`, data_hash `54f5a23c…`, 360 monitored + 200 background traces of 20 unseen sites). Pooled over 5 site-disjoint folds; "at τ" = each fold's inner-chosen threshold, mean ± std over folds:

  | algo / variant | AUPRC (pooled) | FPR @ 90% TPR (pooled) | TPR at τ | FPR at τ | precision at τ |
  |---|---|---|---|---|---|
  | RF full | 0.9970 | 0.0 | 0.9889 ± 0.0062 | 0.0500 ± 0.1118 | 0.9753 ± 0.0552 |
  | RF early | 0.9654 | 0.03 | 0.9444 ± 0.0098 | 0.1100 ± 0.0962 | 0.9341 ± 0.0556 |
  | XGB full | 0.9963 | 0.0 | 0.9806 ± 0.0211 | 0.0550 ± 0.1095 | 0.9725 ± 0.0540 |
  | XGB early | 0.9777 | 0.08 | 0.9667 ± 0.0252 | 0.2000 ± 0.2271 | 0.9003 ± 0.1034 |

  - Background sites flagged at τ (`background_sites_flagged`):
    - RF full: fedora 10/10 as codeberg;
    - XGB full: xkcd 10/10 as go, bbc 1/10 as ubuntu;
    - the early models flag more (e.g. owasp as arxiv: RF 9/10, XGB 10/10).
- **P4 inference latency** (`results/perf/inference_latency.json`, git `d4191c1`, Darwin arm64, 12 CPUs, 560 traces, warm, single-threaded), extract + predict_proba per trace:
  - RF final p50 10.14 ms / p95 11.01 ms / max 26.96 ms; RF early p50 10.02 / p95 10.65 / max 11.76 ms;
  - XGB final p50 0.33 / p95 0.54 / max 0.71 ms; XGB early p50 0.37 / p95 0.46 / max 9.35 ms;
  - feature extraction alone p50 0.20–0.30 ms.
- **P4 registered models** (`configs/live.yaml`; τ from each `artifacts/models/<id>/meta.json`):
  - `m0-baseline-rf-final-e9f480e2` τ 0.6359; `m0-baseline-rf-early-0c0f0c43` τ 0.4783;
  - `m0-baseline-xgb-final-dc757ea8` τ 0.6676; `m0-baseline-xgb-early-ccce2f5c` τ 0.5395.
- **P3 dataset m0** (`results/dataset/report_m0.json`, label LIVE, git `12d2ab9`, data_hash `54f5a23c…`):
  - 560/560 slots OK in 587 attempts; collected 2026-12-13 08:22–10:25 UTC (~2 h 3 min); Chromium 160.0.8195.19, collector `2-646d9caa`, segmenter `1-9fc426e9`.
  - Quarantined 27: late_start 14, cut_before_load 9, nav_error 3, no_segment 1.
  - Per-site quarantine rate: ubuntu 26.8 %, every other site ≤ 9.1 %.
  - Criteria: 12/12 monitored sites ≥ 30 OK and in every round; 20/20 unmonitored sites in every round.
  - Integrity: 0 missing files, 0 row-count mismatches, 0 orphans. 792 813 packets in OK traces.
  - Per-site medians: packets 60 (archlinux) to 6546 (isro); trace duration 0.70 s (kernel) to 16.76 s (bbc).
- **P3 leak check** (`results/phase3/leakcheck.json`, LIVE, git `daee475`): **PASS**.
  - 32/32 visits loaded. 310 TCP connects, all to the SOCKS proxy (306 SOCKS5 handshakes).
  - 0 direct sockets, 0 QUIC, 0 UDP datagrams (87 UDP route probes, which send nothing), 0 host DNS lookups.
  - The idle browser made 0 requests in 15 s.
- **P3 site probe** (`results/phase3/site_probe.json`, run `20261213T072105Z`, 43 candidates × 3):
  - 117/129 visits OK (no_segment 6, consent 3, http_error 3); 36 keep, 7 replace (gitlab, nasa, sourcehut, stackoverflow, thehindu, hackernews, npr).
  - No trace started before navigation (`start_offset_s` min 0.0035 s over 123 traces).
  - `results/phase3/site_probe_code_spares.json`: 15/15.
- **P3 pilot** (`results/phase3/pilot/report_pilot-m0.json`, tag `pilot-m0`): 9/9 OK, files intact.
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
- **archive.org's live loads drift from training (P11 dry run).** On 2026-12-15, 5 of Claude's 7 archive picks were UNKNOWN: the page loaded far lighter (275–700 packets vs 1075–1110 in m0); the 2 correct ones were long loads (~18 s, and the 30 s cap). The early guess (first 50 packets) named archive on all 7. The calibration rehearsal a day earlier had m0 at 36 of 36. Site-side behaviour, not the tunnel; the runbook says how to handle a live UNKNOWN. If it persists, a Mode 0-only calibration (`make calibrate`, ~30 min) is the fix, or replacing the site (user decision, new data).
- **A closing browser's traffic can reach the tunnel seconds later (P11 dry run).** Once, the previous browser's 45 stream closes arrived only as the next browser launched; once, a site's leftover traffic started 4 s after the close. Both were shown as verdicts before the fixes (truth bound at navigation; 10 s after-load window, ADR-019 amendment). Not root-caused in Chromium (headed shutdown timing on macOS is the likely cause); traffic later than 10 s after a close would still show as an unlabelled verdict.
- **Clicking through several acts in a row can add up to one stray verdict (P11 dry run).** One switch is 32–48 packets (dropped under 50), but four switches within 5 s formed a 68-packet segment. Within 10 s of a visit it is tagged `after`; otherwise it shows without ground truth. Runbook: one act click, then a pick.
- **Act 2b's replay misses python (P11 dry run).** The recorded python trace of the act2 playlist reads UNKNOWN against the Mode 1 aware model, every time (replay is deterministic); github and wikipedia come back. The runbook tells the operator.
- **`make up` needs internet even with everything cached (P11).** BuildKit resolves the base image's metadata on Docker Hub; offline it fails. Rung B uses `make up-offline` (no build), so the image must be built the night before. Switching live models (`calibrate-apply`, `models-no-timing`) needs `make up`, hence internet.
- **A full calibration doesn't fit right before a demo (P11).** Measured 100.5 min and 1724 MB for all three modes (Mode 2 alone 42.4 min, 1255.9 MB); Mode 0 alone 28.5 min. The runbook's order is hotspot → timing-free models → (time permitting) a Mode 0-only calibration.
- **Mode 2 slot boundary to float precision (found in P11).** The simulator engine bins an arrival by `floor(t / slot)`, the live scheduler compares `t` with `k · slot`; for an arrival exactly on a boundary (hypothesis found t = 0.85 s, slot 0.05 s) the two can pick adjacent slots. The live tunnel is unchanged (all datasets were collected with it); the property test moves boundary-exact times just past the boundary. No effect on real (continuous) arrival times beyond one slot for a measure-zero set.
- **The `home-wifi` env tag is the phone hotspot (P11).** Name kept (ids and hashes depend on it); DATASET §10 says so.
- **Fixed in P11 (found by the fresh-clone check):** `.gitignore`'s `data/` also hid `tests/unit/data/features_golden.json` (never committed: a fresh clone failed the golden-vector test); the figure-index test filtered hidden dirs on the absolute path (a checkout under `~/.something` failed). Both fixed (`4e6b4d3`).
- **Figures committed before P10 had been drawn with a slightly different layout (P10).** Same data, a few pixels' shift; P10's `make eval` re-rendered and committed them, and the clean room then matched all 35 byte for byte. Dataset-report captions now show the data hash instead of a timestamp. Figures stay informational in the clean-room criterion (the JSON is what must match).
- **Older live-evidence files carry `-dirty` shas (P10 note).** Some phase files (site probe, Act 3 rehearsal, Mode 0 regression) were written while a tracked file was modified; `results/index.json` copies their provenance as is. Since P10, regenerated outputs (`results/`, `docs/RESULTS.md`) no longer mark a sha dirty, so `make eval` results carry the clean sha.
- **No integration or live tests were run in P10.** P10 touched no tunnel, observer or collector code (the console only gained a read-only endpoint, unit-tested); `make lint test` is the evidence. The stack was not restarted.
- **Live Mode 2 leaks more than the simulator said (P9).** Within-set accuracy at the primary point is 0.5556 vs chance 0.3333 (SIMULATED 0.3333). Sites whose traffic outgrows the template are separable by their forced cells, tail and cap hits (`results/exp3/metrics.json`, per site). Possible P11/S-phase knobs, not built: a longer or adaptive tail quantum, templates from closed-loop (live) traces instead of m0, or ending a load only on a template boundary.
- **Mode 2 holds can exceed the budget by ~10 ms (P9).** Max hold 510.5 ms vs D = 500 ms: the slot timer runs on the asyncio loop and sometimes wakes late. The forced-cell rule itself never exceeds D at slot starts (property test).
- **ubuntu.com is slow in Mode 2 (P9).** Closed-loop delay plus its server stalls: some loads exceed the 45 s navigation timeout or are cut before the load event (in every Mode 2 run it needed retries). The live test gives a site one more visit after a navigation timeout. A viewer picking ubuntu in Act 3 may wait long.
- **The overhead session misses 2 of 324 slots** (ubuntu Mode 1, r02#3 and r03#2, exhausted). ubuntu's Mode 1 TO median uses 7 visits instead of 9.
- **Internet outage during the primary Mode 2 run (P9).** ~13:42–15:03 IST on 2026-12-14 every exit connect failed (271 visits quarantined as `nav_error` / `net::ERR_SOCKS_CONNECTION_FAILED`, kept in the index as they happened). The run blocked all 12 sites and spent rounds r03–r05's attempts. The collector now detects an outage (this Mac can't reach the site either), records `offline`, doesn't count it, and waits (`outage` in `configs/collector.yaml`, `8c12adc`). The rest was collected with `--retry-exhausted`.
- **Mode 2 numbers are SIMULATED until P9 (P8).** The simulator approximations are listed in every file:
  - packets, not frames;
  - open loop: a delayed request doesn't delay its response, so TO is a lower bound;
  - cells leave back to back at slot starts;
  - instantaneous template sync.
  - It matched live Mode 1 closely (sim validity), but Mode 2 adds delay, which the open loop can't propagate.
- **Mode 2 is expensive and long on the wire (P8).** The primary point costs a simulated BO of 6.57, and templates last up to 25.6 s, so every load lasts at least its template's length (full-template morphing). Cheaper points leak: coverage 0.9's forced cells mirror the site's excess traffic. Trimming templates to a duration quantile (with the tail handling the rest) is a possible P9/P11 knob, not built.
- **Prefix-trie routing is weak on our traces (P8, ADR-007).** It sent 34 % of traces to their own set at K3 (chance 25 %). Sites in the book are therefore routed by destination (user decision), and the trie serves only other sites. Two consequences: a load to a book site is distinguishable from a load to any other site, and the anonymity set leaks by design.
- **P8 sim-validity / sets were first written with a dirty tree** (doc edits during the background run). They were regenerated on a clean tree (`9493958`), and the committed files carry the clean sha.
- **Mode 1 packets are buckets except when TCP merges records (P7, ADR-016).** Every TLS record is a bucket, but a congestion-limited sender can pack queued records into MSS-sized segments: about 1 in 10 000 packets in the m1 dataset (`results/phase7/mode1_size_hist.json`), more on full-speed bulk uploads. Pacing on the kernel's unsent queue would avoid it; not done for a deliberately naive mode.
- **The demo browser's after-load traffic can be classified (P7).** A site's late requests (github) and the close burst can form kept segments in Mode 1. The console tags them `after` so they never replace the page verdict (ADR-016 item 11), but the observer still predicts them. The tag also covers anything else that starts on the tunnel while a demo visit runs or within 3 s of its close.
- **TO across datasets is drift-dominated (P7).** Exp 2's TO compares sessions ~7 h apart (page load −0.0571 mean, although Mode 1 adds no delay). Quote BO from Exp 2; TO waits for the P9 interleaved `overhead` dataset.
- **Mode 1 early models are weak (P7).** Validation F1 at τ during training was 0.53 (RF early) / 0.50 (XGB early) vs 0.96 for the finals (training-fold numbers, not test metrics): the first 50 padded packets look alike. On the dashboard early guesses are provisional anyway.
- **Intermittent integration failure (P7).** In 2 of 4 `make test-int` runs this session one test failed. In the rerun it was `test_tunnel_resilience.py::test_client_disconnect_mid_stream_frees_both_ends`, whose 15 s "idle tunnel" precondition timed out (a stream still active, likely a lingering half-closed stream after real-site browsing); the first run's output wasn't kept. The next 2 full runs were 22/22. The test is unchanged; if it recurs, log the active streams when the wait times out.
- **A viewer waits ~7–13 s per pick (P6).** In the rehearsal, the final guess came 7.35–13.39 s after the click (`results/phase6/act1_rehearsal.json`). That covers waiting for a quiet tunnel (idle gap + margin), the browser launch, the load and the 2.5 s cut. Early guesses come sooner. The runbook tells the operator to wait for FINAL. P11 may shorten the quiet-tunnel wait.
- **TO in Mode 0 is only site/network drift (P6).** In the rehearsal, debian loaded in 11.06 s against its 4.22 s m0 median (TO +162.3 %, on screen only). The gauge's caption says so in Mode 0. In Modes 1/2, TO mixes this drift with the real cost. The fair TO is the interleaved `overhead` dataset (EXPERIMENTS §3.4, P9).
- **Every visit leaves a short "close burst" segment (P6).** After the browser closes, a few packets (e.g. 2–38) open a segment that the segmenter discards (< 50). The verdict panel keeps the last verdict and shows "Listening: segment n has k packets (under 50 is dropped as noise)". It does not switch to "Reading…" unless a visit is loading or the segment reaches 50 packets.
- **The headed demo browser opens on the Mac's main screen (P6).** With the dashboard full-screen on the projector, decide in P11 which screen shows what (DEMO_RUNBOOK §2).
- **Replay ground truth needs the console running before each replayed trace starts (P6).** A trace announced before the console connected shows "no ground truth", which is honest.
- **Live confidence can sit near τ (P6).** debian's final was 65 % against τ 0.64 in the rehearsal (correct, but close). Network calibration is P11.
- **Starlette's TestClient warns that it uses httpx** (deprecation warning in `make test` output, harmless). If it becomes an error, swap to its successor or httpx's ASGI transport plus a WS test client.
- **The Mode 0 closed world is at the ceiling (P4).** On 12 sites through an unpadded tunnel, Exp 1 top-1 is 0.99–1.00. The shuffled-label control rules out label leakage, and the first five packet sizes alone already carry much of the signal (a terminal-only check, not saved). All rounds come from one afternoon on one network (below), so live accuracy on another network may be lower (P11 calibration). Say "on our dataset" when quoting.
- **Open-world false positives are whole look-alike sites (P4).** FPR at τ swings between folds (RF full 0.0500 ± 0.1118) because a fold's FPR jumps by 0.25 when one of its 4 background sites is mistaken for a monitored site on every visit (fedora → codeberg for RF, xkcd → go for XGB). In the demo, a viewer browsing such a site may get a confident wrong label. The early models flag more background sites; show early predictions as provisional (P5/P6).
- **RF is ~30× slower than XGB per prediction** (`results/perf/inference_latency.json`), but still ~10 ms. Fine for live use; worth knowing for replay at high speed.
- **Models are not backed up** (`artifacts/` is gitignored). They retrain from the dataset in ~20 s with the same ids (the P10 clean room confirmed it: `make eval` trains them in a fresh clone). The same goes for the P8 Mode 2 books and sets (`uv run cipherpeek mode2 sets && uv run cipherpeek mode2 build`, deterministic, seconds) and the sweep cache (`artifacts/exp3_sim/`, ~23 min to recompute in the clean room). The parity-m0 data is released since P10 (`data-parity-m0-home-wifi-20261214`).
- **ubuntu.com stalls intermittently (P3).**
  - 11 of the 27 m0 quarantines are ubuntu (nav_error 3, cut_before_load 4, late_start 3, no_segment 1). A terminal-only diagnostic showed one of ubuntu.com's own scripts taking 11.96 s in one load: the server, not the tunnel.
  - Live (P5/P11), a live ubuntu visit may produce a split or slow trace.
  - If it gets worse, replace it with linuxmint (probe 3/3 OK). That needs the user's approval and 30 fresh traces.
- **Two retried slots fall outside their round's time block.** ubuntu r03#2 and r05#3 used up their attempts and were collected at 10:23/10:25 UTC with `--retry-exhausted`. Every other round is a contiguous 23–25 min block.
- **All 5 m0 rounds come from one afternoon on one network.** LORO folds therefore measure within-session variation, not day-to-day drift. Drift is handled by later rounds/env tags (DATASET §10) and P11 calibration.
- **archlinux traces are tiny** (56–66 packets vs the observer's 50-packet floor). Only 1 of its 31 attempts was quarantined (late_start).
- **The launcher depends on Playwright's default feature list** (ADR-012). The preflight fails loudly if a Playwright upgrade grows that list: copy the new names into `configs/collector.yaml`.
- **The probe's recommendation rule changed mid-session** (cap hits → replace). `site_probe.json` was re-summarised from the saved lines (`--summarise`), and that run's `meta.json` was derived from the first summary of the same run.
- **One unnamed traffic annotation** (`annotation#68163855`, 2 requests to an ad-network host on bbc) appeared in one earlier leak-check run. It went through SOCKS (not a leak) and didn't recur in the final run.
- **Extra kept segments after a load (decided in P5).** A site with irregular post-load activity can produce a second kept segment after the main trace (P2 probe: github r3, 59 packets). The live pipeline predicts every kept segment. The demo launcher closes the browser once the load is cut, so follow-ups are rare: 0 in the 12 live e2e visits. In one terminal smoke visit (not saved), github's late upload arrived 2.66 s after the page went quiet and was split off, and that load's final was UNKNOWN (its early was right).
- **Live RF predictions are slower than the offline benchmark (P5).** Live p50 is ~23–29 ms, against offline 10.14 ms. A terminal-only check in the container (not saved) timed warm, back-to-back RF predictions like the offline figure, so the cost is predicting "cold" once per load. One live final took 106.11 ms (bitbucket, the largest trace); p95 stays within 100 ms. Fix plan (ADR-014): switch the default to XGB or use a warm worker thread, then re-measure (P11).
- **Live e2e numbers vary run to run (P5).** The e2e ran 3 times this session. Only the last, on a clean tree, is kept and cited (the first two outputs were overwritten). It is small-n evidence. Early predictions are unknown more often than finals, so the dashboard should show early as provisional.
- **ubuntu's upstream volume is bimodal** (~119 KB or ~50 KB per load) in m0 and in the parity rounds. A site property, not the browser mode (P5 parity traffic table).
- **Intermittent capture-order mismatch in `test_capture_filter.py` (P5).** In 1 of 4 full integration runs this session, the observer's packet list differed from the independent reference capture at one position: an outgoing 36 B packet against an incoming 1448 B one. WS drops were 0 and capture drops 0. 3 isolated reruns of the test and the next 3 full runs were green. Most likely the two independent taps queued near-simultaneous packets of opposite directions in a different order. P5 code emits events synchronously in capture order. The threat-model test is left unchanged (rule 1); if it recurs, investigate with per-packet timestamps.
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
### 2026-12-19 — Finalization (✅ Phase 11 closed)
- **Asked by the user:** finalize the project and polish the README.
- **Wording:** terms unified in docs, code, UI, configs and tests. The UI says "Reset demo" and "User opened". Network calibration renamed its parameter and JSON keys (`target_env`, `target_rounds`, `n_target_traces`); `results/calibration/calib-rehearsal.json` was regenerated with `cipherpeek calibrate fit`, same numbers.
- **Stored rehearsals** (`results/phase6`, `phase7`, `phase9`, `phase11`): only label text changed ("User opened", "Reset demo") and the pointers to deleted screenshots were removed. Every measured value is unchanged (checked leaf by leaf).
- **Screenshots:** 48 old files removed (user OK). New ones come from `scripts/dashboard_screens.py --replay` (host-only, no Docker) and `--results`.
- **README:** rewritten, with a results table that `test_readme_results_table_matches_the_results` ties to the JSON.
- **Video:** header and end card simplified, scene 8 narration re-recorded (same voice, one clip), replay screenshot instead of a rehearsal one. `video/scripts/audio.sh` was missing its executable bit (fixed).
- **11.8 dropped:** a screen recording is no longer needed; the explainer video is rung D.
- **Not run:** integration and live tests (Docker was off). No tunnel, capture or model code changed beyond names and comments.

### 2026-12-15 — Explainer video (not a phase task; Phase 11 stays 🟡 at 11.8)
- **Asked by the user:** a ~3-minute narrated demo video for first-time, non-technical viewers (concept → research → what we built → the three acts), ElevenLabs narration, good motion design. This is **not** the 11.8 backup video (a screen recording of the live demo, still open).
- **Built:** `video/` (Remotion 4, React → MP4; see `video/README.md`). Nine narrated scenes + a title sting: hook, envelope analogy → real traces, research timeline (citations from RESEARCH.md), architecture + "what the observer sees", Act 1 / 2 / 3 with measured numbers, the live dashboard (rehearsal screenshot) + reproducibility, takeaway. Dashboard palette and fonts; burned-in captions (`CipherPeekDemoNoCaptions` without).
- **Honest numbers:** `video/scripts/extract.py` reads every on-screen and narrated number from `results/**.json` by JSON pointer (40 values, each shown with its file + LIVE/SIMULATED label) and fills the narration template, asserting each verbal claim against the value. Packet visuals are real `(t, direction, length)` traces from `data/traces/` (Mode 2: three loads that followed the same template, the selection rule written in the file).
- **Audio:** the key the user pasted was an ElevenLabs API key *ID* (the API answered `api_key_id_used_as_api_key`), so narration + music came from the user's ElevenLabs account through the claude.ai connector: voice "Rishab – Warm Documentary Narrator", `eleven_v4`, 9 clips (~1,260 credits); music `eleven_music_v2_5`, 192 s instrumental (1,440 credits). Committed as mp3 (`video/public/voiceover/`, `video/public/music/bed.mp3`); `scripts/audio.sh` derives the −16 LUFS, 5 % faster (pitch-preserving) narration and the stretched music bed.
- **Output (gitignored):** `video/out/CipherPeek-Demo-3min.mp4`: 1920×1080, 30 fps, H.264 + AAC 320k, 2:59.5, 77.9 MB, audio −14.0 LUFS / −1.2 dBTP (`scripts/master.sh`). Every scene checked frame by frame from stills and from the final MP4.
- **Checks:** `make lint test` green (590 passed); `npx tsc` + `eslint` clean in `video/`.

### 2026-12-15 — Phase 11 session 2: cold-start dry run (🟡: 11.9 done; 11.8 video deferred by the user)
- **Cold start:** the user ticked Docker's start-at-login and restarted the Mac; the session began 3 min after boot (Docker up, stack down, Mac on the phone hotspot, external display). `make test` 583 passed.
- **Run 1 (Claude ran §2's commands; the user drove the dashboard from Claude's summary of §2–§3):** `make up` 18 s, `make console`, `make preflight` 15/15 PASS in 41 s. Issues logged from the observer and console records:
  1. Source → Replay played act1's Mode 0 traces against the Mode 1 aware attacker → three UNKNOWNs. **Fixed** (`bb54969`): the replay switches to the act's model first.
  2. A pick's truth bound to the previous browser's late close burst (wikipedia shown ✗ while its real load was ✓). **Fixed** (`59dce8a`): truth binds at a new `navigating` stage.
  3. A site's leftover traffic 4 s after the close took the verdict panel (no ground truth). **Fixed** (`2c5e8f8`): after-load window 10 s, safe since fix 2 (unit test).
  4. The final Reset was skipped (operator slip) and rapid act clicking made one stray verdict; live UNKNOWNs for archive (site drift), go once, ubuntu. **Runbook** (`2ed5f69` + this commit): always Reset, one act click then a pick, how to handle a live UNKNOWN, replay control and replay determinism.
- **Run 2 (`make down` first; the user followed only DEMO_RUNBOOK.md on GitHub):** `make up` 11 s, preflight 15/15 in 35 s; Act 1 → 2a → 2b → 3a → 3b → Reset all as scripted; no stray verdicts. Claude then verified the replay fix through the dashboard's endpoints (the user skipped that extra step) and Act 2a/2b replays.
- **Docs:** ADR-019 amendment; ARCHITECTURE live view (binding stage); DECISIONS P7 note (window); DEMO_RUNBOOK §3–§4; BUILD_PLAN 11.9 + two acceptance criteria ticked. `make lint test` green (590 passed; 583 at the start of the session).
- **Deferred:** 11.8 backup video (user's choice); Phase 11 stays 🟡 until it exists.

### 2026-12-14/15 — Phase 11: Demo hardening & delivery (🟡: 11.1–11.7 done; 11.8/11.9 need the user)
- **Kickoff answers (user):** the demo network is only reachable at demo time; phone hotspot available (and every dataset was collected over it); slot ~5 min; display unknown (both layouts documented); full three-mode calibration rehearsal approved (mobile data).
- **Decisions (ADR-019):** preflight drives the real console path; act presets server-side from `configs/demo.yaml` (replay uses the act's model tag, so rung C shows the aware acts); act playlists = the interleaved overhead session (never trained on), the console reporting collection kinds as the site's kind; `make up-offline` for rung B; hotspot first; calibration under its own env with env-qualified rounds, a held-out round, an explicit apply and a minimum-gain margin; timing-free models as column-picking pipelines (existing ids unchanged).
- **Built:** `cipherpeek.preflight`, `cipherpeek.calibration`, `console.acts`, `/api/act`, `/api/reset`, the Act row + Reset in the dashboard, `demo playlists`, multi-env `Selector`, `train_one(groups=…)`, scripts `calibrate.sh`, `ladder_offline.sh`, `restore_data.sh`, `dashboard_screens.py --kiosk`, Make targets `preflight`, `playlists`, `up-offline`, `replay-host`, `calibrate`, `calibrate-apply`, `models-no-timing`, `restore-data`; README final, DEMO_RUNBOOK final (5-minute script, Q&A re-checked: morphing/overhead/limits edited, three new answers), RESULTS.md calibration section.
- **Evidence:**
  - `make lint test` 583 passed (546 at kickoff);
  - fresh clone from GitHub in a temp dir: `make setup` + `make test` 582 passed, 1 skipped (Mode 2 books not built) after the two fixes it found;
  - preflight live PASS 15/15 (~40 s), replay 11/11, host 8/8;
  - fallback ladder: A′ = every live run (the Mac is on the hotspot); A = the same commands on another uplink (not available here: demo time); B and C with Wi-Fi off (`scripts/ladder_offline.sh`, log `logs/ladder-offline-20261214T175159Z.log`); the act presets in rung C (screenshot `p11-rungC-act3b-1920.png`);
  - calibration rehearsal + timing-free models live (Measured results); kiosk rehearsal (Measured results).
- **Found along the way:** a cached `make up` fails offline (→ `up-offline`); the overhead traces' kind made the UI call a correct replayed guess a false alarm (→ site kind in the console); the preflight's replay check could take a verdict from the replay already running (→ only segments after the `source` message); the calibration rule would have switched models on a 2-of-108 difference (→ `min_gain`); a fresh clone lacked the feature golden vector and failed a path-dependent test (→ fixed).
- **Docs:** ADR-019; ARCHITECTURE §14 (endpoints, act row), §16 (configs), §17 + §17.1; DATASET §10 (env = hotspot, calibration); EXPERIMENTS §2.1; SETUP §5; BUILD_PLAN 11.1–11.7 ticked with notes; CLAUDE.md command table.

### 2026-12-14 — Phase 10: Evaluation harness + results write-up (✅)
- **Decisions (ADR-018):** a results registry (`configs/results.yaml`) assigns every `results/` file to the command that writes it; `make eval` = `cipherpeek eval all` (trains missing live models, runs the offline groups in order, logs runtime, then index + report); the clean room compares canonical JSON hashes (timing files by inputs, figures for information); regenerated outputs no longer mark a sha dirty; dataset figures caption the data hash; the parity traces are released.
- **Built:**
  - `cipherpeek.eval.all|registry|repro|report` + `templates/RESULTS.md.j2`; CLI `eval all|index|clean-room`, `cipherpeek report`; `make eval`; new dependency `jinja2`;
  - `results/index.json`, `results/repro/{eval_runtime,clean_room}.json`, `docs/RESULTS.md` (generated), `docs/POSTER_NOTES.md`, `docs/references.bib`;
  - console `GET /api/results/index` + dashboard "All figures" gallery (`FigureIndex.tsx`); `scripts/dashboard_screens.py --results`;
  - tests: `test_eval_all.py`, `test_eval_repro.py`, `test_results_md.py` (number provenance, fresh render, no digits in the template or the poster notes), `test_provenance.py`, console index tests.
- **Evidence:** `make lint test` 546 passed; `make eval` on a clean tree reproduced the committed results (24/24) and was committed; clean room 24/24 + 35/35 figures (`results/repro/clean_room.json`); results view 39/39 figures; citation pass against arXiv / USENIX / NDSS / Crossref.
- **Released:** `data-parity-m0-home-wifi-20261214` (77 index lines, 0.4 MB; restored by the clean room).
- **Found along the way:**
  - every `make eval` step after the first stamped `-dirty` (the run rewrites tracked results) → fixed in `git_sha()`;
  - the committed figures had been drawn with a slightly different layout in earlier phases (same data) → re-rendered once; now byte-reproducible;
  - the gallery crashed on files whose `data_hash` is per dataset (an object) → guarded; found by the screenshot check;
  - a tracked test file was edited while the clean-tree `make eval` ran; it was set aside before any result was written with a dirty sha (checked: none);
  - prose in the report template that could go stale was rewritten to state numbers, not conclusions; "holds at most D ms" corrected (the measured max hold exceeds the budget by ~10 ms, a P9 known issue).
- **Docs:** ADR-018; ARCHITECTURE §15–§17; EXPERIMENTS §1; DATASET §9 (parity release); RESEARCH (citation pass, BibTeX keys); BUILD_PLAN (all P10 boxes + as-built notes); the CLAUDE.md command table.

### 2026-12-14 — Phase 9: Mode 2 live in the tunnel + Exp 3 (✅)
- **User decision:** the primary Mode 2 dataset includes the 20 unmonitored sites × 5 rounds × 1 visit (as in Mode 1).
- **Decisions (ADR-017):**
  - a Mode 2 cell = one 1426 B record of frames packed first in, first out;
  - the live slot scheduler runs `morph.engine`'s rules (property-tested slot by slot);
  - a page load starts only with a new stream (OPEN) after 2.5 s of wire quiet (found before collection: the browser's close burst would otherwise have started a template after every visit);
  - routing by destination with the trie as fallback, synced by `CONTROL{op:"template"}`;
  - every operating point with a book loads at start, selectable live (deviation from "hot-reload");
  - the segmenter cap is unchanged.
- **Built:**
  - `tunnel/morphing.py`, `tunnel/policies/mode2.py`, CONTROL `template`, slotted shaper, `PolicyBook` with variants, `PUT /mode {mode, config_id}`, held-frame counters, book mounts;
  - collector: m2 tags, `collect overhead`, index `shaping_held_frames` + `mode2`, the outage guard (`offline`);
  - console/dashboard: the operator-only Mode 2 line, mean hold on the TO gauge, the Exp 3 LIVE results card;
  - `cipherpeek eval exp3`; `scripts/dashboard_screens.py --act3`; `scripts/collect_p9_rest.sh`;
  - tests: `test_morphing.py`, `test_tunnel_mode2.py`, `test_collector_overhead.py`, `test_eval_exp3.py`, collector outage test, console Mode 2 test, integration Mode 2 tests, live `test_mode2_browsing.py`.
- **Evidence:**
  - `make lint test` 517 passed; `make test-int` 23 passed; live: `browser_smoke` + Mode 1 passed, and the Mode 2 live test passed in 3 of 4 runs. The failing run was ubuntu's 45 s navigation timeout (`logs/live-p9-final.log`, gitignored), which led to the one-retry rule; the rule's run (`logs/live-p9-mode2.log`) needed no retry.
  - Datasets `m2-794bb4c0` (460), `m2-8a00befa` (144), `m2-3425320e` (144) and the overhead session (322), all released and restore-tested.
  - `results/exp3/*`, regenerated on a clean tree (identical apart from created_at/git_sha).
  - `results/phase9/act3_rehearsal.json` + `docs/screenshots/p9-*`.
- **Found along the way:**
  - An **internet outage (~13:42–15:03 IST)** failed 271 visits and blocked every site in the primary run. The outage guard was added and the run resumed with `--retry-exhausted`.
  - A running shell script was edited mid-run (`collect_resilient.sh`), then restored; the overhead loop lives in `collect_p9_rest.sh` instead.
  - Two commits went in with a failing test (a pipe through `tail` hid the exit code; a console card pointed at a value not generated yet). Both were caught right away and amended before any push.
- **Docs:** ADR-017 (with evidence); ARCHITECTURE §6.3–§6.6; DATASET §5, §7–§9; EXPERIMENTS Exp 3 + §3.4; THREAT_MODEL §7; DEMO_RUNBOOK Act 3 (+ an honest Act 3 line); BUILD_PLAN (amendment + all P9 boxes); the CLAUDE.md command table.

### 2026-12-14 — Phase 8: Mode 2 design + offline simulator + templates (✅)
- **User decisions:**
  - **Mode 2 routes by destination** (the client knows the site it connects to), with the radix trie as the router for sites outside the book. Chosen after the probes showed prefix routing finding the right set ~30–40 % of the time.
  - **Primary operating point K3-P2-D500-q1.**
- **Papers read:** Chameleon (full text) and Lightening the Load (arXiv v2) → ADR-007 (Accepted).
- **Calibration** (terminal-only, before the design was fixed):
  - per-trace supersequence templates cost 3–12× (timing jitter);
  - per-slot quantile templates cost ~1×, but their forced cells leak;
  - early-prefix routing is weak;
  - `group_hint` sets cost ~5× more padding.
- **Built:**
  - `cipherpeek.morph`: `config`, `bursts` (bursts, slots, demand, prefix symbols), `trie` (radix trie + seeded draw), `engine` (slot schedule, forced cells, regularized tail), `sets` (exhaustive partition), `build` (books, client view, config id, JSON), `cli`;
  - `configs/mode2.yaml`;
  - `cipherpeek.eval.simulate` (Mode 1 + Mode 2) and `cipherpeek.eval.exp3_sim` (sets report, sim validity, sweep, Pareto front, operating-point rule, summary, figure);
  - `cipherpeek mode2 sets|build`, `cipherpeek eval sim-validity|exp3-sim`;
  - `configs/experiments.yaml` `sim_validity` / `exp3_sim`, and the generated `configs/mode2_points.yaml`;
  - console results cards for Exp 3 SIMULATED and the simulator check;
  - tests: `test_morph.py`, `test_simulate.py` (hypothesis: add-only, FIFO, within budget, deterministic), `test_eval_exp3_sim.py`.
  - Threat-model tests strengthened: `cipherpeek.morph` is operator-side, and `artifacts/mode2/` is scanned.
- **Evidence:**
  - `make lint test` green (see the wrap-up commit);
  - `results/exp3_sim/{sets,sim_validity,pareto}.json` + `pareto.png`, labelled SIMULATED and regenerated by command (a re-run gave identical JSON apart from created_at/git_sha);
  - books `artifacts/mode2/templates_{273e37b1,78c3e045,4611ba0e}.json`.
  - No stack, browsing or data collection this phase.
- **Found and fixed along the way:**
  - the first design (trie routing for every load, coverage 0.75) gave top-1 0.650 at BO 5.38 in a probe, which led to the routing decision;
  - a docstring-wrapped threat-model test was rewrapped;
  - the shared test helpers moved to `tests/unit/morph_fakes.py`.
- **Docs:**
  - ADR-007 Accepted with evidence;
  - ARCHITECTURE §6.6 (P8 design), §16, §17;
  - THREAT_MODEL §6–§7 (Mode 2 leaks, new test rows);
  - EXPERIMENTS §4 + Exp 3 as built (front on overall top-1, fixed before the sweep);
  - RESEARCH (papers read);
  - BUILD_PLAN (amendment + all P8 boxes);
  - the CLAUDE.md command table.

### 2026-12-13/14 — Phase 7: Shaping engine + Mode 1 + live switching + Exp 2 (✅)
- **User decision:** the Mode 1 dataset includes the 20 unmonitored sites × 5 rounds × 1 visit (so the aware attacker is open-world like the baseline).
- **Decisions (ADR-016):**
  - one synchronous shaper per session and end, with stateless policies;
  - CONTROL `set_mode`/`ack` with seq numbers: the exit checks support + config id, acks in the new mode or refuses; the client reverts on refusal and re-sends its mode first after a reconnect;
  - Mode 1 = buckets 512/1024/1426 + DATA splitting + Poisson PAD at 20/s per direction while active, no delay;
  - activity = OPEN/OPEN_OK or DATA with payload (500 ms); cover only into an empty transport buffer;
  - config id hashes `{algo, params}` (tag `m1-62992b9a`); unseeded defense randomness;
  - BO_live counts padding + PAD only;
  - defense-aware = the exact mode tag, and an aware attacker follows mode switches;
  - the collector switches the tunnel into the tag's mode;
  - the demo browser's after-load segments are tagged by the console;
  - known limitation: TCP can merge records.
- **Built:**
  - `tunnel/shaper.py`, `tunnel/policies/{__init__,mode0,mode1}.py`, `tunnel/control.py`; session/client/exit/control_api wired; `configs/tunnel.yaml` `shaping`;
  - collector: exit stats, mode tags `m1-<id>`/`pilot-m1-<id>`, `ensure_mode`, defense config files, `shaping_delay_ms` + pad/dummy in the index;
  - console: shaping delay on the TO gauge, aware by mode tag, follow-the-mode, after-load tagging, results cards for Exp 2 + sizes;
  - dashboard: mode tag/sync, TO caption, "after load" pins;
  - `eval/exp2.py` + `eval/sizes.py` (`cipherpeek eval exp2|size-hist`, `configs/experiments.yaml` `exp2`/`size_hist`);
  - `scripts/shaper_regression.py`, `scripts/dashboard_screens.py --act2`;
  - tests: `test_shaper.py`, `test_tunnel_modes.py`, `test_eval_exp2.py`, `test_eval_sizes.py`, `tests/integration/test_mode_switching.py`, `tests/live/test_mode1_browsing.py`, plus console/collector additions.
- **Evidence:**
  - `make lint test` → 460 passed; `make test-int` → 22 passed (2 consecutive full runs; intermittent failure in Known issues); `uv run pytest -m live` → 2 passed (browser smoke in Mode 0, all 12 monitored sites in Mode 1).
  - **Acceptance 1:** `tests/integration/test_mode_switching.py` (0→1→0 ×4 during a 50 MB download, byte-exact, no reconnect; Mode 1 transfers byte-exact with every TLS record a bucket); browsing in Modes 0 and 1 (live tests).
  - **Acceptance 2:** `results/dataset/report_m1-62992b9a.json` criteria met; release `data-m1-62992b9a-home-wifi-20261213`, restore tested (same data_hash).
  - **Acceptance 3:** `uv run cipherpeek eval exp2` regenerates `results/exp2/*`; a second run was identical apart from created_at/git_sha.
  - **Acceptance 4:** Act 2 from the dashboard, `results/phase7/act2_rehearsal.json` + `docs/screenshots/p7-act2*-1920x1080.png`.
  - Mode 0 regression pass; Mode 1 size histogram; 4 aware models load in the observer (`/models`).
- **Found and fixed along the way:**
  - the P1 tests assumed CONTROL is ignored and Mode 0 forever (cumulative counters);
  - bulk uploads can merge records (documented, records tested);
  - close bursts and late requests became kept segments in Mode 1 (console `after` tag; the first version missed late requests, found by the Act 2 rehearsal);
  - mode tags didn't change with Mode 1's code (ALGO in the config id);
  - a YAML label with commas split a flow mapping;
  - the importance-shift panels shared a y axis and showed XGB's labels on the RF panel.
- **Docs:**
  - ADR-016; ARCHITECTURE §6.3–§6.5 final + §11, §14, §16, §17;
  - DATASET §7–§8 + collected datasets; EXPERIMENTS Exp 2 + size histogram as built;
  - THREAT_MODEL (mode switching is visible; after-load tag);
  - DEMO_RUNBOOK Act 2 rehearsed; SETUP Phase 7 notes; the CLAUDE.md command table; BUILD_PLAN (all P7 boxes).

### 2026-12-13 — Phase 6: SOC dashboard (✅)
- **User decision:** visual direction **A · Seismograph** (from three options: Seismograph, Redacted intercept, Bench oscilloscope).
- **Decisions (ADR-015):**
  - one console process, one UI WebSocket: observer messages forwarded in order, packets ≤ 20 Hz with counted thinning, ~2 Hz status, bounded per-client queues, per-component "disconnected";
  - ground truth joined on the console side and bound to the next segment;
  - demo visits on one worker thread that owns the Playwright session; `demo_visit` gained a `progress` callback;
  - BO from client counters around a visit, TO against a measured m0 page-load median (new `cipherpeek eval baselines`); in Mode 0 the TO caption says it's only drift;
  - mode, attacker and model buttons are data-driven (the client's new `supported_modes`, the loaded `/models`);
  - results view from files plus JSON pointers;
  - numbers in B612 with tabular figures (B612 Mono's decimal point read as a space).
- **Built:**
  - `cipherpeek.console`: `config`, `stream`, `hub`, `links`, `visits`, `labels`, `results`, `api`, `cli` → `cipherpeek console serve`;
  - `configs/console.yaml`; `eval/baselines.py` + `cipherpeek eval baselines` + `baselines` in `configs/experiments.yaml`;
  - `dashboard/web` (Vite 8 + React 19 + TS 7, `@fontsource` fonts): waveform with pinned guesses, What the observer sees, the observer's guess, site picker, gauges, control strip, health bar, REPLAY banner, results view;
  - `make web` / `web-dev` / `console`; `scripts/dashboard_screens.py` (+ `--act1`);
  - client `/status` → `supported_modes`;
  - tests: `tests/unit/test_console_stream.py`, `tests/unit/test_console_api.py`, `tests/threat_model/test_console_label_free.py`.
- **Evidence:**
  - `make lint test` → 424 passed; `make test-int` → 19 passed (after the stack rebuild with `supported_modes`).
  - **Acceptance 1:** `make web` (npm ci + type-check + build) then `uv run cipherpeek console serve` → `GET /` 200, title "CipherPeek · observer console", all panels in `docs/screenshots/p6-idle-*.png`.
  - **Acceptance 2:** Act 1 from the UI. `scripts/dashboard_screens.py --act1 github,rust,debian` clicked the site picker: 3 of 3 final guesses matched ground truth (`results/phase6/act1_rehearsal.json`, screenshots `p6-act1-*`).
  - **Acceptance 3:** REPLAY banner and magenta frame in `p6-replay-*` (Docker replay) and `p6-host-replay-*` (rung C, stack down: client/exit "unreachable", replay verdicts ✓ against the index). BO/TO "—" in `p6-idle-*`.
  - **Acceptance 4:** console backend unit tests green; the threat-model test's label leak was mutation-checked (an injected label in `/model` failed it).
  - No browser console errors or warnings in any screenshot run.
- **Found and fixed along the way:**
  - a conditional error row shifted the grid, hiding the lower row;
  - replay time 0.0 was treated as missing (no shading or pin);
  - negative times before a load printed as "+-x";
  - the browser's close burst replaced the last verdict;
  - B612 Mono's decimal point read as a space;
  - the screenshot script raced the previous visit's "Done" and timed the early guess on the previous verdict;
  - the TO gauge in Mode 0 was easy to misread as tunnel cost;
  - the worker's busy flag cleared after its final event.
- **Docs:** ARCHITECTURE §14 final (+ §6.4, §15–§17); ADR-015; THREAT_MODEL §5.6/§6; EXPERIMENTS §3.4 as built; DEMO_RUNBOOK §2 + Act 1 on the dashboard + rungs B/C + troubleshooting; SETUP Phase 6 notes; the CLAUDE.md command table; BUILD_PLAN (all P6 boxes).

### 2026-12-13 — Phase 5: Live inference, Mode 0 vertical slice (✅)
- **Decisions (ADR-014):**
  - live default RF;
  - preload + version-check every `live.yaml` pair, never fatal;
  - pair bound at segment start (swap applies from the next segment);
  - early at the meta's n, final at cutoff, inline;
  - `latency_ms` = trigger → WS hand-off, with `cutoff_lag_ms` reported separately;
  - label-free replay playlists with a virtual clock (capped at the next packet), and the live capture kept running during replay;
  - the demo launcher = the shared launcher, headed, with a dwell until the observer cut the load;
  - parity design: counterbalanced headed/headless rounds in one session, flag rule fixed before collection.
  - **ADR-011 → Accepted:** parity not flagged.
- **Built:**
  - `observer/inference.py` (ModelBank, LoadedModel, load_bank) and `observer/replay.py` (Playlist, ReplaySource);
  - service: two sources, inference, set_model/set_source, runtime block;
  - API `GET /models`, `POST /model`, `GET|POST /source`; `observer serve --source replay`; `observer tail` prints predictions;
  - `collector/demo.py` + `cipherpeek demo visit|playlist`;
  - `collect run --kind parity --headed`, the `parity-m0` tag, the index `headless` field, `scripts/collect_parity.sh`;
  - `eval/parity.py` + `eval/live_e2e.py` (`cipherpeek eval parity|live-e2e`);
  - config sections `inference`/`replay` (observer.yaml) and `parity`/`live_e2e` (experiments.yaml);
  - tests: 37 unit/threat-model + 3 integration.
- **Evidence:**
  - `make lint test` → 388 passed; `make test-int` → 19 passed (3 full runs green after one intermittent failure, see Known issues).
  - **Acceptance 1:** `cipherpeek demo visit python` with `observer tail` → `[live] seg 13 EARLY -> python … python 0.87 (26.1 ms)` then `[live] seg 13 FINAL -> python … python 0.92 (31.3 ms, cutoff +320 ms)` (`logs/p5-acceptance-tail.log`, local).
  - **Acceptance 2:** `results/perf/live_latency.json`, p95 within target, one max over with a note + fix plan.
  - **Acceptance 3:** `make down` (0 cipherpeek containers), then `observer serve --source replay`: `/health` `{"source":"replay"}`, and the tail showed `[replay]` early + final for wikipedia, github, rust in order (`logs/p5-host-replay-tail.log`, local).
  - **Acceptance 4:** `results/phase5/parity_check.json` + `live_e2e_m0.json` exist; decisions in ADR-011/014.
  - In the container, all 4 models load (`GET /models`). `cipherpeek models check` OK.
  - The m0 data_hash is unchanged after the index field was added (`data report` to scratch → `54f5a23c…`).
- **Found along the way:**
  - A replayed trace was announced before the previous segment's cut at high speed. Fixed: the service cuts first (same cut).
  - `tail` lines were invisible when redirected (stdout buffering).
  - `make down` removes the test origin.
  - Live RF predictions are slower than offline (cold model).
  - The github late upload can split off.
- **Docs:**
  - ARCHITECTURE §10 final API + §11, §13, §16, §17, §20; ADR-011 outcome; ADR-014;
  - DATASET (parity, `headless`, playlists); THREAT_MODEL §5.6/§6; EXPERIMENTS §3.5;
  - DEMO_RUNBOOK fallback B/C; SETUP Phase 5 notes; the CLAUDE.md command table; BUILD_PLAN (all P5 boxes).

### 2026-12-13 — Phase 4: Features, models, Exp 1 + Exp 4 (✅)
- **Decisions (ADR-013):**
  - the index read side moved to `common.index`, with new label-index boundary tests;
  - a versioned 84-feature extractor with a golden test;
  - the registered models are open-world, final + early;
  - `early_n` 50 lives in `configs/models.yaml` and the model meta (not `live.yaml`);
  - open-world folds test on all traces of group i;
  - search budget 12, single-threaded parallel fits;
  - τ: per outer fold in Exp 4, on all rounds for the deployed models;
  - Exp 1 shuffled-label control;
  - binary-aware artifact scan.
- **Built:**
  - `common/index.py`, `common/paths.py` (artifacts/results);
  - `features/{tabular,sequence}.py`;
  - `models/{config,dataset,cv,metrics,algos,search,train,registry,cli}.py`;
  - `eval/{config,harness,plots,exp1,exp4,latency,cli}.py`;
  - `configs/{models,experiments,live}.yaml`;
  - CLI `train`, `models list|check`, `eval exp1|exp4|latency`;
  - 88 new unit + threat-model tests (351 total), plus `tests/unit/model_fakes.py` (a synthetic on-disk dataset).
- **Evidence:**
  - `make lint test` → 351 passed.
  - `cipherpeek train` → 4 models; `cipherpeek models check` → all 4 OK.
  - Retraining gave identical model ids (`configs/live.yaml` unchanged).
  - Exp 1 and Exp 4 were each run twice: JSON identical (excluding `created_at`/`git_sha`), PNGs byte-identical.
  - Mutation checks: an injected `common.index` import in `features`, an open-world fold letting the test round into training, and a planted hostname in `results/` are each caught.
  - The `results/`, `configs/live.yaml`, model meta/pickles and feature-cache scan finds no hosts or URLs.
- **Found along the way:**
  - RF scored 1.0 on every fold, so a label-shuffle check was added (at chance).
  - A zstd parquet matched `://` by chance, so the scanner now decodes parquet and leaves short patterns out of binary scans.
  - PR-curve direct labels collided, so they are now nudged apart.
  - Measured fit times allowed a larger search budget (8 → 12).
- **Docs:**
  - ARCHITECTURE §9, §10, §12, §13, §15, §16;
  - EXPERIMENTS §2.3, §3.2, §5, Exp 1, Exp 4;
  - ADR-013; THREAT_MODEL §5–§6; DATASET §7; SETUP Phase 4 notes;
  - the CLAUDE.md command table; BUILD_PLAN (all P4 boxes).

### 2026-12-13 — Phase 3: Collector + Mode 0 dataset (✅)
- **User decisions:**
  - env tag `home-wifi`; the Mac may run long jobs;
  - **site list approved** from probe evidence, with gitlab → bitbucket (trace-cap hits) and nasa → isro (packet-cap hits, autoplay media).
- **Decisions (ADR-012):**
  - **One merged `--disable-features`.** Chromium keeps only the last copy; a second list re-enabled Playwright's suppressions, which also explains P2's pre-navigation packets.
  - **Secure DNS off** in Local State: its DoH probes tried direct sockets from an idle browser.
  - **Headed UA in both modes.**
  - **Adaptive dwell** until the observer's recording finishes.
  - **New quality rules:** `close_in_trace`, `noise_start` (vs launch), `late_start` (found by the probe: a discarded fragment cut off the load's start; collector schema 2), `cut_before_load`, `tunnel_reconnect`, `capture_drop`.
  - **Cap-hit traces are kept and flagged.**
  - **The probe recommends replacing sites that hit a cap.**
  - **Pilot kept apart** as `pilot-m0`.
  - **No parallel lanes** (3.12 skipped: one lane took ~2 h).
- **Built:** the `cipherpeek.collector` package and its CLI (`collect probe|run|leakcheck`, `data report|pack|unpack`):
  - `config` (`configs/collector.yaml`, `configs/sites.yaml`), `browser` (shared launcher + preflight), `apis`, `visit`, `quality`, `index`, `plan`, `run`, `probe`, `leakcheck`, `report` (4 PNGs, dataviz reference palette), `pack` (pyarrow zstd);
  - `common/provenance.py`; `scripts/collect_resilient.sh`;
  - 75 unit tests.
- **Evidence:**
  - `make lint test` → 263 passed; `uv run pytest -m live` → 1 passed.
  - Probe: 117/129, then 15/15 for the code spares.
  - Leak check **PASS** (0 non-proxy connections; idle browser 0 requests).
  - Pilot 9/9.
  - Full run 560/560 OK in 587 attempts (~2 h). `data report` → criteria met: True, integrity clean.
  - `data pack` → 3.3 MB archive, `shasum -c` OK. `gh release create data-m0-home-wifi-20261213` (2 assets).
  - **Restore tested:** `gh release download` into a temp dir, `data unpack --data-dir`, then `data report` → identical `data_hash` and totals; a second unpack was a no-op.
  - No hostnames or URLs in any `results/` file; no forbidden files tracked.
- **Found along the way:**
  - httpx logged every API poll at INFO, so it's now silenced.
  - The leak check first keyed SOCKS on a source type Chromium 160 doesn't use; it now counts `SOCKS5_CONNECT` events.
  - Annotation `109891200` is `reporting` (page-requested reports), classified as page-associated.
  - `git_sha()` treated an untracked results file as dirty; untracked files are now ignored.
  - The heatmap was clipped with 1 round, so it now has a minimum width.
  - The ubuntu stall was diagnosed as the site's server.
- **Docs:**
  - DATASET §2–§7, §9 and §12 final, plus the "Collected datasets" table;
  - ARCHITECTURE §11; ADR-012;
  - SETUP Phase 3 notes; the CLAUDE.md command table;
  - BUILD_PLAN boxes (3.12 marked skipped).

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
