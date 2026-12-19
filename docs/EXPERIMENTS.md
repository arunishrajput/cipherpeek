# CipherPeek — Experiments & Metrics

> Implements brief §7–§8. This file defines **how** we measure, never **what** we expect. Results live only in `results/`.

## 1. Principles
1. **Measured only.** No expected or literature values are presented as ours. Anything not yet measured shows as "—".
2. **Provenance.** Every result JSON records the data selector + hash, git sha, versions and seeds (§6).
3. **Labels.** Every result is tagged **LIVE** (traces collected through the real tunnel), **SIMULATED** (offline simulator applied to recorded traces) or **REPLAY** (recorded traces replayed through the live pipeline). These labels are never mixed in one number. Mixed figures must use a visible legend.
4. **Splits by round** (§2). Never random per-trace splits.
5. **Strongest tuned attacker.** For each defense we tune the attacker's hyperparameters and report the best, following the HTTP/2 WF paper's blueprint (§5).
6. **Reproducible.** `make eval` regenerates everything from stored traces (Phase 10). *As built:* `make eval` = `cipherpeek eval all` runs every offline experiment in the order of `configs/results.yaml`, then rebuilds `results/index.json` and `docs/RESULTS.md`; the clean-room check (`cipherpeek eval clean-room` → `results/repro/clean_room.json`) reruns it from a fresh clone with the released datasets and compares each result JSON with the committed one (sha256 of the canonical JSON without `created_at` / `git_sha`; timing files are re-measured, so only their inputs are compared; ADR-018).

## 2. Data & splits

### 2.1 Datasets
| Mode tag | Content | Collected in |
|---|---|---|
| `m0` | 12 monitored × 5 rounds × 6 visits, plus ~20 unmonitored × 5 rounds × 2 visits | P3 |
| `m1-<cfg>` | 12 monitored × 5 rounds × 6 (unmonitored optional) | P7 |
| `m2-<cfg>` | primary point 5 rounds × 6; secondary points 3 rounds × 4 ("reduced") | P9 |
| `parity` | demo-launcher (headed) visits, never used for training | P5 |
| `overhead` | interleaved modes per site (see §3.4) for fair TO | P9 |
| env `<env>` (same mode tags) | small network calibration set (`configs/calibration.yaml`; the new network's last round is held out: home vs timing-free home vs home + new network, `results/calibration/<env>.json`, ADR-019) | P11 |

### 2.2 Closed-world split: leave-one-round-out (LORO)
- 5 rounds → 5 folds. Each fold tests on one round and trains on the other four.
- Every round contains every monitored site (asserted), so the folds are stratified by construction.
- Hyperparameter search uses **inner** LORO on the training rounds only.
- Report the mean ± std over folds, plus per-fold values.

### 2.3 Open-world split
- Unmonitored **sites** are partitioned into 5 disjoint groups (seeded, `configs/models.yaml` → `seeds.cv`). Round *i* is paired with group *i* (both in sorted order).
- Fold *i* tests on the monitored traces of round *i* plus **every** trace of the unmonitored sites in group *i* (all rounds). It trains on the traces that are neither in round *i* nor in group *i*. No unmonitored test site is ever seen in training, and no training trace comes from the test round. *(Refined in P4: "all rounds of group i" gives 40 background test traces per fold instead of 8; the test sites are unseen either way.)*
- Inner folds (search, threshold) repeat the same construction on the outer fold's training side: 4 rounds paired with the 4 remaining groups.
- Classes: the 12 monitored sites + `unmonitored`.
- `cipherpeek.models.cv` checks every fold on construction: disjoint train/test, test round absent from training, every class on both sides, no unmonitored site on both sides.

## 3. Metrics

### 3.1 Closed world
- **Top-1 / top-3 accuracy**, **macro-F1**, and a **confusion matrix** (row-normalized).

### 3.2 Open world
Unknown rule: predict `unknown` if the argmax is `unmonitored` **or** the max monitored probability is below threshold τ.
- **TPR (recall)** = monitored test traces predicted as their *correct* site ÷ all monitored test traces.
- **FPR** = unmonitored test traces predicted as *any* monitored site ÷ all unmonitored test traces.
- **Precision** = correct monitored predictions ÷ all monitored predictions (wrong-site predictions count as false positives).
- **PR curve** by sweeping τ; **AUPRC**; **FPR @ 90% TPR**. If 90% TPR is never reached, report "not reached" and the maximum TPR.
- **Operating threshold** for live use: the τ that maximizes F1 on the **inner validation folds** (never the test fold), stored in the model meta.
- **Exact computation (P4, `cipherpeek.models.metrics`):** each trace gets a predicted site (the monitored class with the highest probability) and a score (that probability, or −∞ when the argmax is `unmonitored`, i.e. unknown at every τ). A trace counts as a monitored prediction when score ≥ τ. τ is swept over the distinct observed scores (tied scores form one threshold).
  - AUPRC = Σ over thresholds in descending order of ΔTPR × precision (the step-wise "average precision" form, starting from TPR 0). TPR may never reach 1 (wrong-site and unknown traces), so the area can stay below 1.
  - FPR @ 90% TPR = the FPR at the highest τ whose TPR ≥ 0.9.
  - Best-F1 ties go to the higher τ.
- **Evaluation (Exp 4):** for each outer fold, τ is chosen on that fold's inner validation folds and the test fold is scored at that τ. The **deployed** τ in each registered model is chosen by the same rule on the open-world folds of all rounds (`cipherpeek train`).

### 3.3 Mode 2 specifics
Let S(s) be the anonymity set of the true site s, with |S| = K.
- **Overall top-1** (12-way), as in §3.1.
- **Set-level accuracy** = P(the predicted site's set == S(s)). This measures the leakage of set membership (`THREAT_MODEL.md` §7).
- **Within-set accuracy** = accuracy when the attacker's prediction is restricted to the K sites of S(s) (argmax over their probabilities). It is compared against the chance baseline **1/K**.
- Optional (S3): information-theoretic leakage estimate per mode.

### 3.4 Overhead
- **Bandwidth overhead (offline):** for site s and mode m, `BO_s = (median bytes_total(m, s) − median bytes_total(m0, s)) / median bytes_total(m0, s)`. Report the mean over sites, plus per direction.
- **Time overhead (offline):** `TO_s = (median page_load_ms(m, s) − median page_load_ms(m0, s)) / median page_load_ms(m0, s)`, using Navigation Timing `loadEventEnd − startTime` from the collector. Also report an on-wire variant using trace duration.
- **Fairness for TO:** network conditions drift between collection phases, so TO is computed primarily on the **`overhead` dataset**. That dataset interleaves the modes per site in the same session (e.g. m0, m1, m2, m0, …; 3 rounds × 3 visits per mode). The TO computed from the main datasets is a secondary figure.
  - *As built (P9, `cipherpeek collect overhead`):* each round shuffles every monitored site × visit × mode together (seeded), and the tunnel is switched live before each visit; lines are `kind: overhead` with tags `overhead-<tag>`. `cipherpeek eval exp3` computes per site the median page load (and trace duration, bytes) of each mode relative to Mode 0 **of the same session** → `results/exp3/overhead_interleaved.json`.
- **Live gauges (dashboard):**
  - `BO_live = (wire_frame_bytes − raw_frame_bytes) / raw_frame_bytes` over the current or last page load. "Wire" counts every frame byte in both directions (headers + payload + padding + PAD frames); "raw" counts the headers + payload of real frames only. BO_live is therefore 0 in Mode 0 by construction.
  - `TO_live = (page_load_ms of this launcher visit − median m0 page_load_ms for the site) / median m0` (median from `results/baselines/page_load_m0.json`), shown alongside the summed shaping delay reported by both ends.
  - Both show "—" until data exists.
  - **As built (P6):** BO_live uses the client's counters (it sees every frame of both directions) read at the visit's launch and after its close; it updates live during the visit. The TO reference file is produced by `cipherpeek eval baselines` (median over the OK m0 traces of `baselines.page_load` in `configs/experiments.yaml`, with n and provenance). The shaping delay reads "—" until the tunnel ends report it (P7). In Mode 0, TO_live is only load-time variation against the collection median (no shaping), and the dashboard says so.

### 3.5 Live / performance
- **Inference latency:** time from segment cutoff (or early-n reached) to the prediction being emitted, reported as p50/p95 → `results/perf/`. Target < 100 ms (NFR-1).
  - **As built (P5):** the observer measures each inference itself (`latency_ms`, `time.perf_counter`), from the trigger (the early model's n-th packet processed, or the cutoff) to the prediction handed to the WebSocket broadcaster: `to_trace` + features + `predict_proba` + the unknown rule. WebSocket delivery is not included. `cipherpeek eval live-e2e` collects these from the live stream → `results/perf/live_latency.json`.
  - **Cutoff lag**, reported beside it and not part of the target: how long after the silence deadline (last packet + `idle_gap_s`) the cut was made. A tick cuts `tick_lag_s` behind the clock unless the next packet arrives first (ADR-004). So after a page's last packet, the final prediction appears about `idle_gap_s` + cutoff lag + inference latency later.
- **Live end-to-end accuracy:** small-n LIVE checks (P5, P11) are reported as counts (e.g. "k of n correct") with their n, never as a headline accuracy. "Correct" uses the open-world rule at τ (not unknown and top-1 = the true site), and `top1_match` ignores τ.
- **Browser parity (P5, ADR-011):** the live models, exactly as the observer runs them, on headed demo-browser visits vs a headless control interleaved in the same session (`results/phase5/parity_check.json`). The flag rule was fixed before collection: flag if the headed correct-at-τ rate of the primary final model is more than `parity.flag_drop` (0.10) below the control's.

## 4. Simulation rules (SIMULATED)
- The simulator only adds padding, PAD packets and delay to recorded **m0** traces, and respects the delay budget. Its property tests guarantee that real data is never dropped or reordered.
- Simulator validity is checked by simulating **Mode 1** and comparing against **live** Mode 1 results (`results/exp3_sim/sim_validity.json`). The gap is reported next to every SIMULATED claim.
- **Operating-point rule (P8):** from the SIMULATED Pareto front, pick (a) the knee (the point with maximum distance from the line between the extremes), (b) the lowest-BO point on the front, and (c) the most private point whose delay budget is still demo-acceptable. Each choice is justified in `configs/mode2_points.yaml`.
  - *Refined in P8, before the sweep ran (ADR-007):* the front is (mean BO over sites, **overall 12-way top-1** of the strongest retrained attacker). Within-set accuracy is relative to 1/K, so it can't be compared across K; it is reported beside every point.
  - The knee is computed with both axes scaled to the front's range.
  - "Demo-acceptable" = `exp3_sim.demo_max_delay_ms` (500 ms), fixed in `configs/experiments.yaml` before the sweep.
- **As built (P8):**
  - `cipherpeek eval sim-validity` → `results/exp3_sim/sim_validity.json`: Mode 1 simulated on the m0 traces vs the live Mode 1 dataset, with the same attackers. It covers aware LORO on each, zero-shot from m0 on each, trained on sim / tested on live and the reverse, and per-site traffic changes vs m0.
  - `cipherpeek eval exp3-sim` → `results/exp3_sim/pareto.{json,png}` + `configs/mode2_points.yaml`:
    - every m0 monitored trace is shaped with a Mode 2 book built without its own round;
    - the attacker (RF and XGB, nested LORO; the higher mean top-1 is the point's attacker) is retrained on the simulated traces;
    - finished points are cached in `artifacts/exp3_sim/` (resumable).
  - The simulator's approximations are listed in every file (`cipherpeek.eval.simulate.APPROXIMATIONS`). The main ones: packets not frames; open loop, so the simulated TO is a lower bound; destination routing uses the site label as the live client uses the destination.

## 5. Attacker strength
- RF and XGBoost (core); DF-style CNN (S1).
- Per (mode, algo): a seeded random search over `configs/models.yaml`, using inner LORO. The best configuration is reported, together with the search budget.
- **As built (P4):** `search.n_iter` configurations (12) are drawn without replacement from each algorithm's grid (`seeds.search`). Closed world scores each by mean top-1 over the inner folds; open world by AUPRC over the pooled inner validation predictions. Ties go to the configuration drawn first. The best is refit on the whole training side. All fits of one call run as one parallel batch, each single-threaded with `seeds.model`, so the results don't depend on the process count (unit-tested). Each result JSON records every fold's chosen configuration and inner score.
- **Defense-aware** = trained on traces of the same mode and config (LORO). **Baseline** = trained on m0 and applied zero-shot.

## 6. Result file conventions
- Path: `results/<exp>/metrics.json` + figures `results/<exp>/*.png`.
- Every JSON has a top-level `provenance` block:
```json
{
  "experiment": "exp1",
  "label": "LIVE",
  "created_at": "<ISO-8601>",
  "git_sha": "<sha>",
  "data_selector": {"env": "...", "mode_tag": "m0", "kind": ["monitored"]},
  "data_hash": "<sha256 of sorted trace ids + file hashes>",
  "versions": {"feature": "<FEATURE_VERSION>", "segmenter": "<SEGMENTER_VERSION>", "cipherpeek": "<pkg version>"},
  "seeds": {"cv": 0, "search": 0}
}
```
- Figures carry their label (LIVE / SIMULATED / REPLAY) in the title or a corner badge.

---

## Exp 1 — Closed-world identification with zero decryption (Mode 0)
- **Question:** how accurately can sites be identified from `(t, direction, length)` alone?
- **Data:** `m0`, monitored only.
- **Procedure:** LORO (§2.2); RF + XGB tuned (§5); a timing-ablation variant (timing feature group off) to show robustness to network drift.
- **As built (P4):**
  - three variants per algorithm (`configs/experiments.yaml`): `full`, `no_timing` (no feature reads `t`), and `early` (features of `truncate(trace, early_n)`, the live early-prefix model);
  - each variant is its own nested LORO;
  - std is the sample std over the 5 outer folds; "pooled" = all out-of-fold predictions;
  - the confusion matrix and feature importances come from the `full` models (importance normalised per fold model, then mean ± std over folds; RF = mean decrease in impurity, XGB = gain).
- **Control (P4):** `controls.shuffled_labels` refits each outer fold's best configuration on the same training traces with permuted labels and scores the untouched test round. Results near chance (1/12) show the pipeline can only learn from the traffic features, not from row order or split structure.
- **Outputs:** `results/exp1/metrics.json` (top-1, top-3, macro-F1 per algo, per fold, mean ± std; ablation), `confusion_<algo>.png`, `feature_importance_<algo>.{png,json}`.
- **Phase:** P4.

## Exp 2 — Does naive padding survive a retrained attacker? (Mode 1)
- **Data:** `m0` and `m1-<cfg>`, monitored.
- **Procedure:** (a) **baseline zero-shot**: m0-trained models (fit on all m0 rounds) evaluated on all m1 traces; (b) **defense-aware**: LORO on m1; (c) feature-importance comparison m0 vs m1 (which features carry the signal after padding); (d) BO/TO of Mode 1 (§3.4).
- **Outputs:** `results/exp2/metrics.json`, `accuracy_drop_rebound.png`, `importance_shift.png`, `overhead_m1.json`.
- **As built (P7, `cipherpeek eval exp2`, `configs/experiments.yaml` → `exp2`):**
  - data: `m0` and `m1-62992b9a` (ADR-016), monitored, home-wifi; the two selections must contain the same sites;
  - per algorithm (RF, XGB), three closed-world numbers:
    - `m0_loro`: nested LORO on m0, the "no defense" reference; the same seeded procedure as Exp 1 `full`, repeated so Exp 2 stands alone;
    - `zero_shot`: the configuration searched on m0's LORO folds, refit on every m0 round, applied unchanged to every Mode 1 trace. Mean ± std over the 5 Mode 1 rounds, plus pooled and a confusion matrix;
    - `aware`: nested LORO on Mode 1, with Exp 1's shuffled-label control;
  - `drop_top1 = m0_loro − zero_shot` and `rebound_top1 = aware − zero_shot` (top-1 means);
  - importance shift: feature-group shares of the m0 vs Mode 1 LORO models (`feature_importance_<algo>.json`, `importance_shift.png`);
  - overhead (`overhead_m1.json`): per site, the relative change of the median over OK traces, m1 vs m0:
    - `bo_total` / `bo_up` / `bo_down`: observer trace bytes;
    - `packets_change`;
    - `to_page_load`: Navigation Timing;
    - `to_wire`: trace duration;
    - `framing_bo_m1`: median per visit of the live gauge's (wire − real) / real from the client's counters;
    - `shaping_delay_ms`;
    - mean and median over sites.
  - The two datasets come from different sessions, so TO here mixes the defense's cost with drift (the file says so). The fair TO is the `overhead` dataset (P9).
- **Packet sizes (task 7.6, `cipherpeek eval size-hist`):** per direction, the share of Mode 1 packets whose length is a bucket + 22 B, next to Mode 0 → `results/phase7/mode1_size_hist.{json,png}`.
- **Phase:** P7.

## Exp 3 — Does morphing hold against a retrained attacker, and at what cost? (Mode 2)
- **SIMULATED sweep (P8):** K ∈ {2, 3, 4, 6} × pool P ∈ {1, 2, 4} × delay budgets (config). For each config: within-set accuracy vs 1/K, set-level accuracy, overall top-1, BO, simulated TO → `results/exp3_sim/pareto.{json,png}`, plus `sim_validity.json`.
  - *As built:* the grid also crosses the template coverage `quantile` ∈ {0.9, 1.0}, added with the destination-routing decision (ADR-007).
  - Ablations at K=3, P=2, D=250 ms, coverage 1.0: every load routed by the trie (with the decision at 500 and at 1000 ms), and coverage 0.75.
  - Every point also reports the forced- and tail-cell shares, the share of traces routed to their own set, the max delay, and the open-loop TO.
- **LIVE validation (P9):** for the 2–3 chosen operating points, the same metrics measured on live `m2-<cfg>` traces with a defense-aware attacker (LORO), plus a sim-vs-live comparison → `results/exp3/metrics.json`, `pareto_live_vs_sim.png`, `within_set_vs_chance.png`.
  - *As built (P9, `cipherpeek eval exp3`, `configs/experiments.yaml` → `exp3`):*
    - data: per point its live dataset (`m2-794bb4c0` primary 5 × 6; `m2-8a00befa`, `m2-3425320e` reduced 3 × 4, labelled "LIVE (reduced: 3 rounds)"), monitored only; a point without traces is listed under `missing`, never estimated;
    - attack: RF and XGB with Exp 2's nested LORO (`exp3_sim._loro`, the same code as the SIMULATED sweep); the stronger by mean top-1 is the point's attacker; top-1, set-level, within-set vs 1/K;
    - overhead vs m0 (`overhead_vs_m0`): per site relative change of the median trace bytes (total/up/down), packets, page load and duration, mean and median over sites. Different sessions, so its TO mixes drift in;
    - what Mode 2 did live (`mode2_live`, from the index's `mode2` views): forced and tail cell shares, loads routed to their own set, cap-hit share, max hold, mean hold per held frame;
    - `simulated` (the same point in `results/exp3_sim/pareto.json`, by name) and `sim_vs_live_gap` = live − simulated for top-1, set-level, within-set and BO;
    - the fair TO from the interleaved run → `results/exp3/overhead_interleaved.json` (§3.4).

## Exp 4 — Monitored vs background browsing (open world, Mode 0)
- **Data:** `m0` monitored + unmonitored.
- **Procedure:** the open-world split (§2.3); metrics (§3.2); the live threshold chosen per §3.2.
- **As built (P4):**
  - variants `full` and `early` per algorithm, each a nested CV over the open-world folds;
  - per fold: AUPRC and FPR @ 90% TPR (threshold-free), plus TPR / FPR / precision / F1 / share of monitored traces left unknown at the fold's inner-chosen τ;
  - pooled: the out-of-fold PR curve (stored in the JSON), AUPRC and FPR @ 90% TPR;
  - `background_sites_flagged` lists each unmonitored site that had any trace predicted as a monitored site, and as which one.
- **Outputs:** `results/exp4/metrics.json`, `pr_curve_<algo>.png`.
- **Phase:** P4. Optionally repeated for m1/m2 in P10 if unmonitored defended traces were collected.

## Exp 5 (stretch S2) — Streaming-LLM prompt topics
- **Setup:** a self-hosted streaming LLM behind TLS, reached through the tunnel. ~5 topic categories × ~25 prompts, per mode.
- **Metrics:** topic-classification AUPRC per mode (one-vs-rest, macro), and time-to-first-token (TTFT) overhead per mode.
- **Outputs:** `results/exp5/`.
