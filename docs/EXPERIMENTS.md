# CipherPeek — Experiments & Metrics

> Implements brief §7–§8. This file defines **how** we measure, never **what** we expect. Results live only in `results/`.

## 1. Principles
1. **Measured only.** No expected or literature values are presented as ours. Anything not yet measured shows as "—".
2. **Provenance.** Every result JSON records the data selector + hash, git sha, versions and seeds (§6).
3. **Labels.** Every result is tagged **LIVE** (traces collected through the real tunnel), **SIMULATED** (offline simulator applied to recorded traces) or **REPLAY** (recorded traces replayed through the live pipeline). These labels are never mixed in one number. Mixed figures must use a visible legend.
4. **Splits by round** (§2). Never random per-trace splits.
5. **Strongest tuned attacker.** For each defense we tune the attacker's hyperparameters and report the best, following the HTTP/2 WF paper's blueprint (§5).
6. **Reproducible.** `make eval` regenerates everything from stored traces (Phase 10).

## 2. Data & splits

### 2.1 Datasets
| Mode tag | Content | Collected in |
|---|---|---|
| `m0` | 12 monitored × 5 rounds × 6 visits, plus ~20 unmonitored × 5 rounds × 2 visits | P3 |
| `m1-<cfg>` | 12 monitored × 5 rounds × 6 (unmonitored optional) | P7 |
| `m2-<cfg>` | primary point 5 rounds × 6; secondary points 3 rounds × 4 ("reduced") | P9 |
| `parity` | demo-launcher (headed) visits, never used for training | P5 |
| `overhead` | interleaved modes per site (see §3.4) for fair TO | P9 |
| `calib-<env>` | small venue calibration set | P11 |

### 2.2 Closed-world split: leave-one-round-out (LORO)
- 5 rounds → 5 folds. Each fold tests on one round and trains on the other four.
- Every round contains every monitored site (asserted), so the folds are stratified by construction.
- Hyperparameter search uses **inner** LORO on the training rounds only.
- Report the mean ± std over folds, plus per-fold values.

### 2.3 Open-world split
- Unmonitored **sites** are partitioned into 5 disjoint groups. Fold *i* tests on round *i* of the monitored sites plus unmonitored group *i*, and trains on the other rounds and the other groups. No unmonitored test site is ever seen in training.
- Classes: the 12 monitored sites + `unmonitored`.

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
- **Live gauges (dashboard):**
  - `BO_live = (wire_frame_bytes − raw_frame_bytes) / raw_frame_bytes` over the current or last page load. "Wire" counts every frame byte in both directions (headers + payload + padding + PAD frames); "raw" counts the headers + payload of real frames only. BO_live is therefore 0 in Mode 0 by construction.
  - `TO_live = (page_load_ms of this launcher visit − median m0 page_load_ms for the site) / median m0` (median from `results/baselines/page_load_m0.json`), shown alongside the summed shaping delay reported by both ends.
  - Both show "—" until data exists.

### 3.5 Live / performance
- **Inference latency:** time from segment cutoff (or early-n reached) to the prediction being emitted, reported as p50/p95 → `results/perf/`. Target < 100 ms (NFR-1).
- **Live end-to-end accuracy:** small-n LIVE checks (P5, P11) are reported as counts (e.g. "k of n correct") with their n, never as a headline accuracy.

## 4. Simulation rules (SIMULATED)
- The simulator only adds padding, PAD packets and delay to recorded **m0** traces, and respects the delay budget. Its property tests guarantee that real data is never dropped or reordered.
- Simulator validity is checked by simulating **Mode 1** and comparing against **live** Mode 1 results (`results/exp3_sim/sim_validity.json`). The gap is reported next to every SIMULATED claim.
- **Operating-point rule (P8):** from the SIMULATED Pareto front of (within-set accuracy, BO), pick (a) the knee (the point with maximum distance from the line between the extremes), (b) the lowest-BO point on the front, and (c) the most private point whose delay budget is still demo-acceptable. Each choice is justified in `configs/mode2_points.yaml`.

## 5. Attacker strength
- RF and XGBoost (core); DF-style CNN (S1).
- Per (mode, algo): a seeded random search over `configs/models.yaml`, using inner LORO. The best configuration is reported, together with the search budget.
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
- **Outputs:** `results/exp1/metrics.json` (top-1, top-3, macro-F1 per algo, per fold, mean ± std; ablation), `confusion_<algo>.png`, `feature_importance_<algo>.{png,json}`.
- **Phase:** P4.

## Exp 2 — Does naive padding survive a retrained attacker? (Mode 1)
- **Data:** `m0` and `m1-<cfg>`, monitored.
- **Procedure:** (a) **baseline zero-shot**: m0-trained models (fit on all m0 rounds) evaluated on all m1 traces; (b) **defense-aware**: LORO on m1; (c) feature-importance comparison m0 vs m1 (which features carry the signal after padding); (d) BO/TO of Mode 1 (§3.4).
- **Outputs:** `results/exp2/metrics.json`, `accuracy_drop_rebound.png`, `importance_shift.png`, `overhead_m1.json`.
- **Phase:** P7.

## Exp 3 — Does morphing hold against a retrained attacker, and at what cost? (Mode 2)
- **SIMULATED sweep (P8):** K ∈ {2, 3, 4, 6} × pool P ∈ {1, 2, 4} × delay budgets (config). For each config: within-set accuracy vs 1/K, set-level accuracy, overall top-1, BO, simulated TO → `results/exp3_sim/pareto.{json,png}`, plus `sim_validity.json`.
- **LIVE validation (P9):** for the 2–3 chosen operating points, the same metrics measured on live `m2-<cfg>` traces with a defense-aware attacker (LORO), plus a sim-vs-live comparison → `results/exp3/metrics.json`, `pareto_live_vs_sim.png`, `within_set_vs_chance.png`.

## Exp 4 — Monitored vs background browsing (open world, Mode 0)
- **Data:** `m0` monitored + unmonitored.
- **Procedure:** the open-world split (§2.3); metrics (§3.2); the live threshold chosen per §3.2.
- **Outputs:** `results/exp4/metrics.json`, `pr_curve_<algo>.png`.
- **Phase:** P4. Optionally repeated for m1/m2 in P10 if unmonitored defended traces were collected.

## Exp 5 (stretch S2) — Streaming-LLM prompt topics
- **Setup:** a self-hosted streaming LLM behind TLS, reached through the tunnel. ~5 topic categories × ~25 prompts, per mode.
- **Metrics:** topic-classification AUPRC per mode (one-vs-rest, macro), and time-to-first-token (TTFT) overhead per mode.
- **Outputs:** `results/exp5/`.
