# CipherPeek: poster and slides notes

> **Numbers by reference only.** This page holds the messages, the figure list and the wording.
> It holds no values: every message points to the section of `docs/RESULTS.md` (generated) and
> the JSON pointer its number comes from. When you build the poster or slides, copy each value
> from `docs/RESULTS.md` on that day, together with its label (LIVE / SIMULATED). Never retype a
> number from memory or from an older draft. A unit test keeps digits out of this file.

## The story in one sentence

An observer who sees only the size, direction and timing of encrypted packets can tell which
website you load; naive padding fails once the attacker retrains, and morphing many sites into
shared templates holds the attacker to a small group of look-alikes, at a measurable cost.

## Key messages, in order

| # | Message | Where the number lives | Figure |
|---|---|---|---|
| A | **Encryption hides the content, not the shape.** With nothing but `(t, direction, length)` the attacker names the site almost every time on our dataset. | RESULTS.md → "Exp 1"; `results/exp1/metrics.json#/results/rf/full/mean/top1` (and `/std/top1`) | `results/exp1/confusion_rf.png` |
| B | **The observer really sees only three numbers per packet.** Enforced in code: the capture path stores `(t, direction, length)` and threat-model tests fail if a hostname, IP, port or payload ever reaches it. | `docs/THREAT_MODEL.md` §4–§6, `tests/threat_model/` (pass/fail, no metric) | dashboard panel "What the observer sees" (`docs/screenshots/replay-act1-1920x1080.png`) |
| C | **It also works when the user browses other sites.** Background loads are mostly rejected as unknown; whole look-alike sites are the false alarms. | RESULTS.md → "Exp 4"; `results/exp4/metrics.json#/results/rf/full/pooled/auprc`, `…/mean/fpr`, `…/background_sites_flagged` | `results/exp4/pr_curve_rf.png` |
| D | **Naive padding only fools an attacker who does not retrain.** Padding drops a Mode 0 model; retraining on padded traffic brings the accuracy back. | RESULTS.md → "Exp 2"; `results/exp2/metrics.json#/results/rf/zero_shot/mean/top1` vs `#/results/rf/aware/mean/top1`; cost `results/exp2/overhead_m1.json#/summary/bo_total/mean_over_sites` | `results/exp2/accuracy_drop_rebound.png` |
| E | **Padding moves the signal, it does not remove it.** The early-packet sizes stop mattering; the cumulative byte curve and timing take over. | RESULTS.md → "Exp 2", "Where the signal goes"; `results/exp2/metrics.json#/importance_groups` | `results/exp2/importance_shift.png` |
| F | **Morphing confines the attacker to an anonymity set.** At the primary Mode 2 point the retrained attacker identifies the right set (set membership leaks by design); inside the set, show its accuracy next to chance 1/K and next to Mode 0. | RESULTS.md → "Exp 3", "LIVE at the operating points"; `results/exp3/metrics.json#/points/K3-P2-D500-q1/privacy/within_set`, `…/chance_within_set`, `…/privacy/set_level` | `results/exp3/within_set_vs_chance.png` |
| G | **Privacy costs bandwidth and time, and we measured both fairly.** Time overhead comes from one session that interleaves the modes per site. | RESULTS.md → "Overhead of each defense"; `results/exp3/overhead_interleaved.json#/modes/m2-794bb4c0/summary`, `results/exp3/metrics.json#/points/K3-P2-D500-q1/overhead_vs_m0/summary/bo_total` | `results/exp3/pareto_live_vs_sim.png` |
| H | **Simulation was optimistic, and we say so.** Live Mode 2 leaks more than the offline simulator predicted, because traffic that outgrows its template still shows. | RESULTS.md → "Within-set leakage at the primary point"; `results/exp3/metrics.json#/points/K3-P2-D500-q1/sim_vs_live_gap/top1` and the per-site table | `results/exp3/pareto_live_vs_sim.png` |
| I | **It runs live.** A viewer picks a site; the dashboard shows the observer's view as it happens, an early guess during the load and the final guess once the page goes quiet (the segmenter waits for a silence gap). | RESULTS.md → "The live system"; `results/perf/live_latency.json#/stages/final/p95`, `results/phase5/live_e2e_m0.json#/summary/final` (counts, small n) | dashboard screenshots `docs/screenshots/replay-*` (label REPLAY) |
| J | **Every number is reproducible.** One command regenerates all results from the stored traces; a clean clone reproduced them. | RESULTS.md → "Reproducibility"; `results/repro/clean_room.json#/summary` | — |

## Figure list

| Figure | Shows | Label | Suggested caption (add the values from RESULTS.md) |
|---|---|---|---|
| `results/exp1/confusion_rf.png` | Mode 0 confusion matrix, RF | LIVE | "Without decryption: which site was loaded vs what the attacker said (closed world, our sites)." |
| `results/exp1/feature_importance_rf.png` | which feature groups carry the signal in Mode 0 | LIVE | "Cumulative byte curve and burst shape carry most of the signal." Check against the figure before using. |
| `results/exp4/pr_curve_rf.png` | open world precision-recall | LIVE | "Monitored loads vs never-seen background sites." |
| `results/exp2/accuracy_drop_rebound.png` | Mode 1: accuracy of a static vs a retrained attacker | LIVE | "Padding fools a static attacker, not a retrained one." |
| `results/exp2/importance_shift.png` | Mode 0 → Mode 1 feature-group shares | LIVE | "Padding moves the signal to other features." |
| `results/phase7/mode1_size_hist.png` | packet lengths on the wire, Mode 0 vs Mode 1 | LIVE | "Mode 1 packets collapse onto a few bucket sizes." |
| `results/exp3_sim/pareto.png` | SIMULATED sweep of Mode 2 designs, privacy vs bandwidth | SIMULATED | "Design space explored offline; the chosen points." Keep the SIMULATED badge visible. |
| `results/exp3/pareto_live_vs_sim.png` | the chosen Mode 2 points, LIVE vs SIMULATED, with Mode 0 / Mode 1 for reference | LIVE vs SIMULATED | "Arrows go from the simulated to the measured point." |
| `results/exp3/within_set_vs_chance.png` | within-set accuracy vs chance 1/K, and set-level accuracy | LIVE | "Within-set accuracy against chance 1/K, and set-level accuracy (leaks by design)." |
| `results/exp3/confusion_K3-P2-D500-q1.png` | Mode 2 primary point confusion | LIVE | "Where the confusions fall: inside or across anonymity sets." Check the figure before wording it more strongly. |
| `results/dataset/report_m0_ok_by_site_round.png` | dataset coverage per site and round | LIVE | for a methods panel |

`results/index.json` lists every figure with its label and provenance; the dashboard's results
view shows them all.

## Wording

- Name Mode 2 "**Chameleon-inspired many-to-many morphing with radix-trie template
  synchronisation, adapted from Tor pluggable transports to an HTTPS tunnel**"
  (`docs/RESEARCH.md` §4). Cite papers from `docs/references.bib`.
- Say "on our dataset" with every accuracy: our monitored sites, one network, one browser build.
- Keep the label next to every number: LIVE, SIMULATED (and REPLAY, if a replayed demo is shown).
- Live checks (end to end, parity, rehearsals) are counts with their n ("k of n"), never a
  percentage accuracy.
- For the primary Mode 2 point, do **not** say "near chance inside a set": live within-set
  accuracy is above chance (message H). Say "closer to chance than without morphing" only next to
  the numbers that show it.
- Say the time overhead comes from the interleaved session; the cross-session numbers mix in
  network drift.
- No "first ever" claims. Attribute any paper's result to the paper ("Chameleon reports…"), never
  mix it with ours.

## Demo tie-in

The three acts of `docs/DEMO_RUNBOOK.md` map onto messages A–B (Act 1, Mode 0), D (Act 2,
Mode 1) and F–H (Act 3, Mode 2). The dashboard's results view shows the same figures and reads the
same JSON as this list.
