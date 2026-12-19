# CipherPeek: results

> **Generated file: do not edit.** `uv run cipherpeek report` writes it from the JSON files in
> `results/` (template `src/cipherpeek/eval/templates/RESULTS.md.j2`); `make eval` regenerates
> those files from the stored traces and then this page. Every number below is read from the
> file named next to its table, and a unit test checks that each one appears in a results JSON.
>
> **Labels.** **LIVE**: traces collected through the real tunnel. **SIMULATED**: the offline
> simulator applied to recorded Mode 0 traces. **REPLAY**: recorded traces replayed through the
> live pipeline (no result below is REPLAY). Labels are never mixed in one number; mixed figures
> say so in their badge.
>
> **Scope.** These are measurements on our dataset: 12
> monitored sites, one network (the same phone hotspot throughout), one Chromium build and the site versions of the collection
> days. They are not general accuracy claims (see [Limitations](#limitations)).

## At a glance

The question CipherPeek asks: a passive observer sees only `(time, direction, length)` of an
encrypted tunnel. How well can it name the website, and what does each defense cost when the
attacker retrains on defended traffic? Closed world, 12
sites, chance 0.0833. Accuracies are mean ± std over leave-one-round-out folds.

| Tunnel mode | Label | Attacker | Top-1 accuracy | Bandwidth overhead (mean over sites) | Page-load time overhead, interleaved session (mean over sites) |
|---|---|---|---|---|---|
| Mode 0 (no defense) | LIVE | RF, trained on Mode 0 | 1.0000 ± 0.0000 | reference | reference |
| Mode 1 (naive padding) | LIVE | RF, not retrained | 0.5278 ± 0.0295 | +48.0 % | -0.8 % |
| Mode 1 (naive padding) | LIVE | RF, retrained on Mode 1 | 0.9889 ± 0.0152 | +48.0 % | -0.8 % |
| Mode 2 (morphing, `K3-P2-D500-q1`) | LIVE | RF, retrained on Mode 2 | 0.5556 ± 0.0687 | +682.3 % | +54.1 % |

- **Mode 0:** without any decryption, RF names the site with top-1
  1.0000 on our 12 sites
  ([Exp 1](#exp-1-closed-world-mode-0)).
- **Mode 1:** padding drops a model trained on Mode 0 traffic to
  0.5278; retrained on padded traffic, the same attacker
  gets back to 0.9889
  ([Exp 2](#exp-2-mode-1-naive-padding-vs-a-retrained-attacker)).
- **Mode 2:** at the primary point the retrained attacker picks a site of the right anonymity set
  of 3 with set-level accuracy 1.0000 (set membership leaks by
  design); inside the set it scores 0.5556 against a chance of
  0.3333 (SIMULATED: 0.3333)
  ([Exp 3](#exp-3-mode-2-morphing-vs-a-retrained-attacker)).

Bandwidth overhead uses traces from different sessions; the time overhead comes from the session
that interleaves the modes per site (fair, EXPERIMENTS §3.4). Mode 0 is the reference for both.

## Method in brief

- **Observer.** A passive capture on the tunnel link records `(t, direction, length)` per packet
  and nothing else (docs/THREAT_MODEL.md). One shared segmenter cuts page loads; one shared
  feature extractor (84 features in groups: counts,
  bytes, sizes, timing, bursts, ordering, cumulative curve, early packets) feeds Random Forest
  (RF) and XGBoost (XGB).
- **Splits by collection round.** Every closed-world number is nested leave-one-round-out (LORO):
  each fold tests on one round and trains on the others; hyperparameters are searched on inner
  folds only. Open world (Exp 4) also holds out whole background sites.
- **Strongest attacker.** Each defense is attacked by RF and XGB with a tuned search, and a
  **retrained** (defense-aware) attacker trained on traces of that exact defense; Exp 3 reports
  the stronger of the two per operating point.
- **Mode 1** pads every frame to one of 512 / 1024 / 1426 bytes, splits
  large frames and adds cover frames while a page loads; it never delays real data.
- **Mode 2** (Chameleon-inspired many-to-many morphing with radix-trie template synchronisation,
  adapted from Tor pluggable transports to an HTTPS tunnel) puts sites into anonymity sets of K
  and makes every load in a set follow one of the set's P shared templates of fixed-size cells,
  holding real data back for up to a delay budget of D ms (the measured holds are in Exp 3). A
  load is routed to its set by destination.

## Datasets

| Dataset | Label | OK traces / attempts | Monitored | Background | Rounds | Data hash |
|---|---|---|---|---|---|---|
| `m0` | LIVE | 560 / 587 | 360 | 200 | 5 | `54f5a23c` |
| `m1-62992b9a` | LIVE | 460 / 472 | 360 | 100 | 5 | `2f4b377a` |
| `m2-794bb4c0` | LIVE | 460 / 741 | 360 | 100 | 5 | `f114f947` |
| `m2-8a00befa` | LIVE | 144 / 149 | 144 | 0 | 3 | `490ef573` |
| `m2-3425320e` | LIVE | 144 / 150 | 144 | 0 | 3 | `34be21b8` |
| interleaved overhead session, `overhead-m0` | LIVE | 108 OK | 108 | — | — | `1c7b8e0f` (all three) |
| interleaved overhead session, `overhead-m1-62992b9a` | LIVE | 106 OK | 106 | — | — | `1c7b8e0f` (all three) |
| interleaved overhead session, `overhead-m2-794bb4c0` | LIVE | 108 OK | 108 | — | — | `1c7b8e0f` (all three) |
| headed vs headless parity (`parity-m0`) | LIVE | 72 OK | 72 | — | — | `9f446d98` |

Sources: `results/dataset/report_<tag>.json` (+ figures), `results/exp3/overhead_interleaved.json`,
`results/phase5/parity_check.json`. Each dataset is backed up as a GitHub release
(docs/DATASET.md §9). Quarantined attempts (failed loads, late starts, cut loads) never enter a
dataset; their reasons are counted in each report.

## Exp 1: closed world, Mode 0

*How accurately can sites be identified from `(t, direction, length)` alone?* Source:
`results/exp1/metrics.json` · LIVE · 360 traces
· data `af6d29b5`.

| Attacker | Variant | Top-1 | Top-3 | Macro-F1 |
|---|---|---|---|---|
| RF | all features | 1.0000 ± 0.0000 | 1.0000 ± 0.0000 | 1.0000 ± 0.0000 |
| RF | no timing features | 1.0000 ± 0.0000 | 1.0000 ± 0.0000 | 1.0000 ± 0.0000 |
| RF | first packets only (50) | 0.9972 ± 0.0062 | 1.0000 ± 0.0000 | 0.9972 ± 0.0063 |
| XGB | all features | 0.9944 ± 0.0124 | 0.9972 ± 0.0062 | 0.9943 ± 0.0128 |
| XGB | no timing features | 0.9944 ± 0.0124 | 1.0000 ± 0.0000 | 0.9943 ± 0.0128 |
| XGB | first packets only (50) | 0.9778 ± 0.0232 | 0.9944 ± 0.0076 | 0.9773 ± 0.0240 |

- **Shuffled-label control** (same folds, labels permuted): RF
  0.0889 ± 0.0497,
  XGB 0.0944 ± 0.0301,
  chance 0.0833: the models learn from the traffic,
  not from the split structure.
- The no-timing rows drop every feature that reads `t`; compare them with the full rows to see
  how much the result depends on network timing.

![Exp 1 confusion matrix, RF](../results/exp1/confusion_rf.png)
![Exp 1 feature-group importance, RF](../results/exp1/feature_importance_rf.png)

## Exp 4: open world, Mode 0

*Can the observer tell loads of the monitored sites apart from background browsing it has never
seen?* Source: `results/exp4/metrics.json` · LIVE ·
360 monitored + 200
background traces · background sites held out per fold. "At τ" uses the threshold chosen on each
fold's inner validation folds.

| Attacker | Variant | AUPRC (pooled) | FPR at 90 % TPR (pooled) | TPR at τ | FPR at τ | Precision at τ |
|---|---|---|---|---|---|---|
| RF | full trace | 0.9970 | 0.0000 | 0.9889 ± 0.0062 | 0.0500 ± 0.1118 | 0.9753 ± 0.0552 |
| RF | first packets | 0.9654 | 0.0300 | 0.9444 ± 0.0098 | 0.1100 ± 0.0962 | 0.9341 ± 0.0556 |
| XGB | full trace | 0.9963 | 0.0000 | 0.9806 ± 0.0211 | 0.0550 ± 0.1095 | 0.9725 ± 0.0540 |
| XGB | first packets | 0.9777 | 0.0800 | 0.9667 ± 0.0252 | 0.2000 ± 0.2271 | 0.9003 ± 0.1034 |

Background sites mistaken for a monitored site at τ (a whole look-alike site moves a fold's FPR):
- RF full: fedora 10/10 (as codeberg 10).
- RF early: bbc 5/10 (as github 5); nodejs 2/10 (as bitbucket 2); openstreetmap 1/10 (as debian 1); owasp 9/10 (as arxiv 9); torproject 5/10 (as archive 5).
- XGB full: bbc 1/10 (as ubuntu 1); xkcd 10/10 (as go 10).
- XGB early: bbc 10/10 (as bitbucket 5, python 5); fedora 5/10 (as wikipedia 5); nodejs 5/10 (as bitbucket 5); owasp 10/10 (as arxiv 10); xkcd 10/10 (as go 10).

![Exp 4 precision-recall curves, RF](../results/exp4/pr_curve_rf.png)

## Exp 2: Mode 1 (naive padding) vs a retrained attacker

*Does padding survive an attacker that retrains on padded traffic?* Source:
`results/exp2/metrics.json` · LIVE · 360 traces.
Not retrained = trained on every Mode 0 round, tested on every Mode 1 trace. Retrained = nested
LORO on Mode 1.

| Attacker | Mode 0, trained on Mode 0 | Mode 1, not retrained | Mode 1, retrained | Drop | Rebound | Shuffled-label control (retrained folds) |
|---|---|---|---|---|---|---|
| RF | 1.0000 ± 0.0000 | 0.5278 ± 0.0295 | 0.9889 ± 0.0152 | 0.4722 | 0.4611 | 0.0833 ± 0.0659 |
| XGB | 0.9944 ± 0.0124 | 0.1583 ± 0.0158 | 0.9750 ± 0.0228 | 0.8361 | 0.8167 | 0.0750 ± 0.0211 |

Chance is 0.0833. Drop = Mode 0 − not retrained; rebound = retrained − not
retrained (top-1 means).

**Where the signal goes.** Share of feature importance per group, Mode 0 → Mode 1 (the
"early" group reads the first packets' sizes, which padding equalises):

| Group | RF Mode 0 | RF Mode 1 | XGB Mode 0 | XGB Mode 1 |
|---|---|---|---|---|
| bursts | 0.125 | 0.091 | 0.152 | 0.145 |
| bytes | 0.153 | 0.154 | 0.149 | 0.179 |
| counts | 0.085 | 0.110 | 0.115 | 0.106 |
| cumul | 0.422 | 0.464 | 0.077 | 0.270 |
| early | 0.058 | 0.000 | 0.086 | 0.006 |
| ordering | 0.050 | 0.027 | 0.087 | 0.044 |
| sizes | 0.054 | 0.064 | 0.165 | 0.109 |
| timing | 0.053 | 0.088 | 0.170 | 0.141 |

**Packet sizes on the wire** (`results/phase7/mode1_size_hist.json`, LIVE):
- upstream: 89,290 of 89,300 Mode 1 packets have a bucket
  size (99.99 %); distinct lengths 1,111
  in Mode 0 → 8 in Mode 1.
- downstream: 634,594 of 634,689 Mode 1 packets have a bucket
  size (99.99 %); distinct lengths 1,448
  in Mode 0 → 18 in Mode 1.

![Exp 2 accuracy drop and rebound](../results/exp2/accuracy_drop_rebound.png)
![Exp 2 importance shift](../results/exp2/importance_shift.png)

## Exp 3: Mode 2 (morphing) vs a retrained attacker

Mode 2 groups sites into anonymity sets. Three accuracies matter: overall top-1
(12-way), set-level (did the attacker pick a site of the
right set? Mode 2 leaks this by design, docs/THREAT_MODEL.md §7) and within-set (restricted to
the true site's set), compared with chance 1/K.

### SIMULATED sweep and the chosen operating points

Source: `results/exp3_sim/pareto.json` · **SIMULATED** · every Mode 0 trace
shaped offline by a Mode 2 template book built without its own round; the attacker is retrained
on the simulated traces (stronger of RF / XGB). The operating-point rule is in
docs/EXPERIMENTS.md §4.

| Role | Point | K | P | D (ms) | Coverage | Attacker | Top-1 | Within-set vs 1/K | Set-level | BO | TO (open loop) | Forced cells |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| knee | `K3-P2-D500-q1` | 3 | 2 | 500 | 1.00 | RF | 0.3333 | 0.3333 vs 0.3333 | 1.0000 | +657.0 % | +2.4 % | 0.18 % |
| lowest bandwidth | `K2-P4-D500-q0.9` | 2 | 4 | 500 | 0.90 | RF | 0.6972 | 0.6972 vs 0.5000 | 1.0000 | +238.8 % | +4.9 % | 2.63 % |
| most private within the demo delay | `K6-P4-D500-q1` | 6 | 4 | 500 | 1.00 | RF | 0.1611 | 0.1611 vs 0.1667 | 1.0000 | +1464.1 % | +1.2 % | 0.20 % |

Ablations (one design change each, at the reference point; not on the front):

| Ablation | Attacker | Top-1 | Within-set vs 1/K | Set-level | BO |
|---|---|---|---|---|---|
| `ablation-quantile_0.75` | RF | 0.8750 | 0.8778 vs 0.3333 | 0.9972 | +146.6 % |
| `ablation-trie_routing` | XGB | 0.4361 | 0.6111 vs 0.3333 | 0.6250 | +2565.8 % |
| `ablation-trie_routing_decide_1000ms` | RF | 0.3444 | 0.5111 vs 0.3333 | 0.5722 | +3070.7 % |

**Simulator check** (`results/exp3_sim/sim_validity.json`): Mode 1 SIMULATED on the Mode 0
traces vs the LIVE Mode 1 dataset, same attackers.

| Attacker | Retrained, SIMULATED | Retrained, LIVE | Not retrained, SIMULATED | Not retrained, LIVE | Trained on SIMULATED, tested on LIVE |
|---|---|---|---|---|---|
| RF | 0.9944 | 0.9889 | 0.5556 | 0.5278 | 0.9833 |
| XGB | 0.9694 | 0.9750 | 0.1583 | 0.1583 | 0.9833 |

Bandwidth overhead (mean over sites): SIMULATED +50.8 %,
LIVE +48.0 %. Mode 1 adds no delay, so this
check cannot test how the simulator handles delay (see [Limitations](#limitations)).

![Exp 3 SIMULATED Pareto front](../results/exp3_sim/pareto.png)

### LIVE at the operating points

Source: `results/exp3/metrics.json` · LIVE · each point's live dataset
(monitored sites), nested LORO, the stronger of RF / XGB per point. "Reduced" points have fewer
rounds and visits. Bandwidth overhead here compares sessions hours apart.

| Point | Data | Traces | Attacker | Top-1 | Within-set vs 1/K | Set-level | BO vs Mode 0 | SIMULATED top-1 / BO | Gap top-1 / BO (LIVE − SIMULATED) |
|---|---|---|---|---|---|---|---|---|---|
| `K3-P2-D500-q1` | `m2-794bb4c0`, LIVE | 360 | RF | 0.5556 ± 0.0687 | 0.5556 vs 0.3333 | 1.0000 | +682.3 % | 0.3333 / +657.0 % | +0.2222 / +25.4 % |
| `K2-P4-D500-q0.9` | `m2-8a00befa`, LIVE (reduced: 3 rounds) | 144 | RF | 0.8750 ± 0.0361 | 0.8819 vs 0.5000 | 0.9931 | +306.9 % | 0.6972 / +238.8 % | +0.1778 / +68.1 % |
| `K6-P4-D500-q1` | `m2-3425320e`, LIVE (reduced: 3 rounds) | 144 | XGB | 0.3333 ± 0.0955 | 0.3333 vs 0.1667 | 1.0000 | +1594.2 % | 0.1611 / +1464.1 % | +0.1722 / +130.1 % |

**Within-set leakage at the primary point.** Live within-set accuracy is
0.5556 against chance 0.3333 (SIMULATED
0.3333). Our reading of the per-site table below: a site whose traffic
outgrows its template still shows through forced cells (data that would otherwise exceed the
delay budget), the regularised tail after the template, and loads that hit the template's cap.
Per site at `K3-P2-D500-q1` (strongest attacker, pooled over folds; Mode 2 behaviour as both tunnel
ends logged it):

| Site | Within-set accuracy | Forced cells | Tail cells | Loads hitting the cap | Mean hold per held frame |
|---|---|---|---|---|---|
| archive | 0.500 | 0.32 % | 1.20 % | 0 % | 59.0 ms |
| archlinux | 0.367 | 0.00 % | 0.28 % | 0 % | 63.1 ms |
| arxiv | 0.367 | 0.18 % | 0.47 % | 0 % | 66.9 ms |
| bitbucket | 0.933 | 1.69 % | 1.96 % | 67 % | 83.9 ms |
| codeberg | 0.267 | 0.79 % | 1.40 % | 0 % | 87.5 ms |
| debian | 0.667 | 0.00 % | 0.00 % | 43 % | 54.6 ms |
| github | 0.833 | 0.00 % | 0.01 % | 33 % | 37.9 ms |
| go | 0.567 | 0.01 % | 0.74 % | 0 % | 46.6 ms |
| python | 0.400 | 0.08 % | 0.98 % | 0 % | 65.0 ms |
| rust | 0.533 | 1.48 % | 0.43 % | 0 % | 97.3 ms |
| ubuntu | 0.833 | 1.05 % | 3.49 % | 10 % | 75.4 ms |
| wikipedia | 0.400 | 0.05 % | 0.32 % | 0 % | 54.4 ms |

Feature-group importance at `K3-P2-D500-q1` (RF):
timing 0.361, cumul 0.190, bursts 0.153, ordering 0.128, bytes 0.063, counts 0.059, early 0.047, sizes 0.000.
Every Mode 2 packet is one cell, so the size group carries no signal.

**What Mode 2 did live** (`K3-P2-D500-q1`, 360 visits): loads routed to
their own set 100.0 %; forced cells
0.53 % and tail cells
0.94 % of all cells; loads hitting the cap
12.8 %; mean hold 67.1 ms
per held frame, max hold 510.5 ms against a budget of
500 ms.

![Exp 3 LIVE vs SIMULATED](../results/exp3/pareto_live_vs_sim.png)
![Exp 3 within-set accuracy vs chance](../results/exp3/within_set_vs_chance.png)

## Overhead of each defense

Relative change of the per-site median vs Mode 0, then mean (median) over the
12 monitored sites. **Interleaved** = one session that
shuffles the modes per site and visit (`results/exp3/overhead_interleaved.json`, the fair time
overhead). **Cross-session** = the main datasets, collected hours apart, so their time overhead
mixes in network drift (`results/exp2/overhead_m1.json`, `results/exp3/metrics.json`).

| Mode | Bandwidth, cross-session | Bandwidth, interleaved | Page load, interleaved | On-wire duration, interleaved | Page load, cross-session |
|---|---|---|---|---|---|
| Mode 1 `m1-62992b9a` | +48.0 % (+32.8 %) | +55.7 % (+31.0 %) | -0.8 % (-4.2 %) | +26.5 % (+9.6 %) | -5.7 % (-5.0 %) |
| Mode 2 `m2-794bb4c0` (`K3-P2-D500-q1`) | +682.3 % (+553.9 %) | +749.2 % (+627.3 %) | +54.1 % (+53.3 %) | +298.0 % (+261.4 %) | +61.0 % (+48.9 %) |
| Mode 2 `m2-8a00befa` (`K2-P4-D500-q0.9`) | +306.9 % (+243.7 %) | not measured | not measured | not measured | +92.2 % (+79.6 %) |
| Mode 2 `m2-3425320e` (`K6-P4-D500-q1`) | +1594.2 % (+1060.2 %) | not measured | not measured | not measured | +76.8 % (+66.4 %) |

Mode 1 never holds data (max shaping delay over
360 visits:
0.0 ms). Mode 2 holds data up to its delay
budget, and every load lasts at least as long as the template it follows.

## The live system

- **Live end to end** (`results/phase5/live_e2e_m0.json`, LIVE, one headed
  demo-browser visit per monitored site, small n, so counts): final verdict correct
  11 of 12, unknown
  1, wrong site 0, truth in
  the top-3 12 of 12; early guess
  correct 9 of 12.
- **Live inference latency** (`results/perf/live_latency.json`, segment cut → prediction handed
  to the WebSocket, target under 100 ms):

  | Stage | n | p50 | p95 | max |
  |---|---|---|---|---|
  | early | 12 | 22.57 ms | 27.79 ms | 27.92 ms |
  | final | 12 | 28.90 ms | 63.94 ms | 106.11 ms |

  The cut itself comes 311.4 ms (p50) after the silence deadline, by
  design.
- **Offline inference cost per trace** (`results/perf/inference_latency.json`, re-measured by
  every `make eval`; Darwin arm64, warm, single-threaded,
  feature extraction + prediction):

  | Model | p50 | p95 | max |
  |---|---|---|---|
  | `m0-baseline-rf-final-e9f480e2` | 9.99 ms | 10.78 ms | 19.75 ms |
  | `m0-baseline-rf-early-0c0f0c43` | 10.02 ms | 10.60 ms | 12.56 ms |
  | `m0-baseline-xgb-final-dc757ea8` | 0.33 ms | 0.54 ms | 0.62 ms |
  | `m0-baseline-xgb-early-ccce2f5c` | 0.38 ms | 0.47 ms | 0.71 ms |

- **Headed vs headless parity** (`results/phase5/parity_check.json`): the live RF final model is
  correct on 34 of 36 headed demo-browser
  traces and 36 of 36 headless control
  traces; the rule fixed before collection flags a drop above
  0.10, and the drop is 0.0556
  (flagged: no).

- **Calibration rehearsal** (`results/calibration/calib-rehearsal.json`, LIVE,
  the network calibration workflow run over the same hotspot a day after training, env
  `calib-rehearsal`): the last round is held out and each model's final verdicts are counted
  at its own threshold.

  | Mode | Held-out traces | Home | Home, no timing features | Home + new rounds | Collection | Through the tunnel |
  |---|---|---|---|---|---|---|
  | `m0` | 36 | 1.000 | 1.000 | 1.000 | 28.5 min | 217.3 MB |
  | `m1-62992b9a` | 36 | 1.000 | 0.972 | 1.000 | 29.5 min | 250.4 MB |
  | `m2-794bb4c0` | 36 | 0.583 | 0.667 | 0.556 | 42.4 min | 1255.9 MB |

  Recommendation by the configured rule: **home**
  (most correct final verdicts on the new network's held-out round, pooled over modes; a change from home must gain at least 0.05 of them, else home).

## Reproducibility

- `make eval` (= `uv run cipherpeek eval all`) regenerates every result above from the stored
  traces in the order of `configs/results.yaml`; `results/index.json` lists every file with its
  label, provenance and the command that writes it.
- The last `make eval` took 266.4 s on Darwin
  arm64 (`results/repro/eval_runtime.json`; the SIMULATED sweep came from its
  cache when one existed).
- **Clean-room check** (`results/repro/clean_room.json`): a fresh clone of commit
  `b8bc443`, datasets restored from their releases, `make setup eval` from
  scratch (models trained and the SIMULATED sweep recomputed) reproduced
  24 of 24 result files exactly
  (timestamps and git shas excluded).
  Re-measured timing files are checked for the same inputs only. Figures matched byte for byte:
  35 of 35. The whole
  check took 1817.8 s, of which `make eval` from scratch
  1705.1 s.

## Limitations

From docs/THREAT_MODEL.md §8 (out of scope):

<!-- begin: quoted text, not results -->
- Active attackers (injecting, dropping or delaying packets), endpoint compromise, malicious exits.
- Global adversaries correlating both sides of the exit, and attacks on the exit↔website link.
- Multi-tab or background browsing (single-tab only; multi-tab is stretch S3).
- Open-world beyond our ~20 unmonitored sites. Results are tied to our network, browser build and site versions (drift: brief §6.5–6.6).
- Browser fingerprinting, cookies and other application-layer tracking.
<!-- end: quoted text -->

Measured caveats:

- **Simulation vs live.** The simulator is open loop (a delayed request does not delay its
  response) and works on packets, not frames. On Mode 1 the retrained RF scored
  0.9944 SIMULATED vs
  0.9889 LIVE; at the primary Mode 2 point the gap in
  top-1 (LIVE − SIMULATED) is +0.2222. SIMULATED numbers are
  labelled and never mixed with LIVE ones.
- **Mode 0 is at the ceiling** on 12 sites through an
  unpadded tunnel, with all rounds from one session on one network: LORO folds measure
  within-session variation, not day-to-day drift.
- **Set membership leaks by design** in Mode 2 (set-level 1.0000), and a
  load to a site in the template book is distinguishable from a load to any other site
  (routing by destination, docs/DECISIONS.md ADR-007).
- **Small-n live checks** (end to end, parity, rehearsals) are reported as counts with their n,
  never as accuracy.

## References

Cited as recorded in docs/RESEARCH.md; BibTeX in `docs/references.bib`. No paper's numbers are
presented as ours.

<!-- begin: quoted text, not results -->
- `cui2026chameleon`: Cui, Wei, Shen et al. *Chameleon: Robust Defense Against Tor Website Fingerprinting via Many-to-Many Traffic Morphing*. arXiv preprint, 2026. (arXiv:2608.20160)
- `cebere2026http2`: Cebere, Kumar, Chatel et al. *Understanding the Privacy-Preserving Potential of HTTP/2 Against Webpage Fingerprinting*. Proceedings of the 2026 ACM SIGSAC Conference on Computer and Communications Security (CCS '26), 2026. (arXiv:2609.05119; doi:10.1145/3830454.3846538)
- `khajavi2026lightening`: Khajavi, Wang. *Lightening the Load: A Cluster-Based Framework for A Lower-Overhead, Provable Website Fingerprinting Defense*. Network and Distributed System Security Symposium (NDSS), 2026. (arXiv:2509.01046)
- `deng2025beyond`: Deng, Chen, Yu et al. *Beyond a Single Perspective: Towards a Realistic Evaluation of Website Fingerprinting Attacks*. arXiv preprint, 2025. (arXiv:2510.14283)
- `pulls2023maybenot`: Pulls, Witwer. *Maybenot: A Framework for Traffic Analysis Defenses*. Proceedings of the 22nd Workshop on Privacy in the Electronic Society (WPES '23), 2023. (arXiv:2304.09510; doi:10.1145/3603216.3624953)
- `mcdonald2025whisperleak`: McDonald, Bar Or. *Whisper Leak: a side-channel attack on Large Language Models*. arXiv preprint, 2025. (arXiv:2511.03675)
- `li2026promptecho`: Li, Cui, Chen et al. *From Length to Content: Token-Length Side-Channel Attacks on LLM API Merged Outputs*. 35th USENIX Security Symposium (USENIX Security 26), 2026.
- `zhang2025netecho`: Zhang, Wu, Deng et al. *NetEcho: From Real-World Streaming Side-Channels to Full LLM Conversation Recovery*. arXiv preprint, 2025. (arXiv:2510.25472)
- `wright2009morphing`: Wright, Coull, Monrose. *Traffic Morphing: An Efficient Defense Against Statistical Traffic Analysis*. Network and Distributed System Security Symposium (NDSS), 2009.
- `juarez2016wtfpad`: Juarez, Imani, Perry et al. *Toward an Efficient Website Fingerprinting Defense*. Computer Security -- ESORICS 2016, 2016. (arXiv:1512.00524; doi:10.1007/978-3-319-45744-4_2)
- `hayes2016kfp`: Hayes, Danezis. *k-fingerprinting: A Robust Scalable Website Fingerprinting Technique*. 25th USENIX Security Symposium (USENIX Security 16), 2016.
- `panchenko2016cumul`: Panchenko, Lanze, Zinnen et al. *Website Fingerprinting at Internet Scale*. Network and Distributed System Security Symposium (NDSS), 2016. (doi:10.14722/ndss.2016.23477)
- `sirinam2018df`: Sirinam, Imani, Juarez et al. *Deep Fingerprinting: Undermining Website Fingerprinting Defenses with Deep Learning*. Proceedings of the 2018 ACM SIGSAC Conference on Computer and Communications Security (CCS '18), 2018. (doi:10.1145/3243734.3243768)
- `cai2014tamaraw`: Cai, Nithyanand, Wang et al. *A Systematic Approach to Developing and Evaluating Website Fingerprinting Defenses*. Proceedings of the 2014 ACM SIGSAC Conference on Computer and Communications Security (CCS '14), 2014. (doi:10.1145/2660267.2660362)
- `wang2017walkietalkie`: Wang, Goldberg. *Walkie-Talkie: An Efficient Defense Against Passive Website Fingerprinting Attacks*. 26th USENIX Security Symposium (USENIX Security 17), 2017.
<!-- end: quoted text -->
