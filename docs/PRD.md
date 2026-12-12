# CipherPeek — Product Requirements (PRD)

> Derived from `cipherpeek-project-brief.md` (cited as "brief §N"). Requirement IDs are referenced from `BUILD_PLAN.md` acceptance criteria.

## 1. Problem
Encryption (HTTPS, TLS 1.3, VPNs) hides packet *contents* but not traffic *shape*. Packet sizes, directions, bursts and timing leak which website a person is loading. Most people, and many engineers, assume an encrypted tunnel hides this. CipherPeek makes the leak visible and measurable, and shows what a working defense costs.

## 2. Goals
- **G1** Show live that a passive observer seeing only `(t, direction, length)` of an encrypted tunnel can name the website being loaded.
- **G2** Show that naive padding fails against an attacker who retrains on padded traffic.
- **G3** Show that Chameleon-inspired many-to-many morphing pushes even the retrained attacker towards chance within groups of look-alike sites, and measure the bandwidth and time it costs.
- **G4** Back every claim with reproducible experiments whose numbers come only from our own measurements.

## 3. Non-goals
- Not a production VPN, not a Tor replacement, and no claim of provable security.
- No decryption, MITM or inspection of anyone's traffic.
- No "first ever" or state-of-the-art claims.

## 4. Users
| User | Need |
|---|---|
| **Expo judges** | Understand the threat in about 3 minutes, from a few metres away; interact by picking a site |
| **Operator (the student)** | Run, switch and recover the demo reliably, alone, with a runbook and preflight checks |
| **Reviewers / readers of the write-up** | Methodology, honest numbers, limitations, citations |

## 5. Demo scenario (brief §2)
- **Act 1 — Undefended attack:** a judge picks a monitored site and it opens in the demo browser. The dashboard streams the encrypted packet waveform and names the site with confidence and a top-3 list.
- **Act 2 — Naive padding fails:** switch to Mode 1, and the baseline model is confused. Switch the attacker to the defense-aware model, and it recognises sites again.
- **Act 3 — Morphing wins:** switch to Mode 2, and even the retrained attacker falls to about chance within a set, while the BO/TO gauges show the cost.
- Mode switching happens **live**, without restarting the browser or tunnel.

## 6. Functional requirements

### Tunnel (brief §5.1)
| ID | Requirement | Phase |
|---|---|---|
| FR-T1 | Two-ended tunnel: the client accepts browser connections (SOCKS5 CONNECT) and multiplexes them over **one** encrypted connection to the exit | P1 |
| FR-T2 | The exit decrypts, strips padding, discards dummy frames, and opens the real connections (DNS resolved at the exit) | P1, P7 |
| FR-T3 | Typed, length-prefixed framing that distinguishes real data, padding, dummy and control | P1 |
| FR-T4 | `TCP_NODELAY` on the tunnel; frame sizes become packet sizes in shaped modes | P1, P7 |
| FR-T5 | Live mode switching through an API, without breaking open sessions | P7 |
| FR-T6 | Live counters of real vs sent bytes (per direction) and added delay | P1, P7 |
| FR-T7 | Zero browser breakage in all modes | P1, P7, P9 |

### Defenses (brief §5.2)
| ID | Requirement | Phase |
|---|---|---|
| FR-D1 | Mode 0: plain encrypted tunnel (baseline) | P1 |
| FR-D2 | Mode 1: bucket padding (e.g. 512/1024/MTU) + random dummy packets | P7 |
| FR-D3 | Mode 2: anonymity sets of K sites; traffic morphed toward shared templates built from our traces; radix trie over direction prefixes picks and tracks the template mid-flow | P8, P9 |
| FR-D4 | Defenses only add bytes/packets/delay; templates dominate member traces; overflow fallback (regularized tail) | P8, P9 |
| FR-D5 | Knobs exposed: K, template pool size, delay budget | P8, P9 |

### Collector (brief §5.3)
| ID | Requirement | Phase |
|---|---|---|
| FR-C1 | Automated browsing through the tunnel with a clean browser state per trace | P3 |
| FR-C2 | Background noise disabled (QUIC, updates, Safe Browsing, sync, prefetch), documented | P3 |
| FR-C3 | Traces tagged by site, mode, round, network environment | P3 |
| FR-C4 | Bad traces (timeouts, captchas, consent walls, truncation) detected and quarantined | P3 |
| FR-C5 | 12 monitored × ≥30 traces per mode + ~20 unmonitored; editable site config | P3, P7, P9 |
| FR-C6 | Verification that nothing except the tunnel leaves the browser during a trace | P3 |

### Features & models (brief §5.4)
| ID | Requirement | Phase |
|---|---|---|
| FR-F1 | One deterministic feature extractor shared by training and live use | P4 |
| FR-F2 | ~60 k-FP-style tabular features; timing features can be switched off | P4 |
| FR-F3 | Fixed-length sequence representation (for the CNN) | P4 |
| FR-F4 | RF + XGBoost (core); 1D-CNN (stretch) | P4, S1 |
| FR-F5 | Open-world rejection ("unknown") | P4, P5 |
| FR-F6 | Splits by collection round, 5-fold | P4 |
| FR-F7 | Baseline and defense-aware models per mode | P4, P7, P9 |

### Live inference (brief §5.5)
| ID | Requirement | Phase |
|---|---|---|
| FR-L1 | Page-load segmentation identical to the training cutoff | P2, P5 |
| FR-L2 | Top-3 + confidence + "unknown" | P5 |
| FR-L3 | Hot-swap baseline ↔ defense-aware model | P5 |
| FR-L4 | Replay mode that streams recorded traces through the same pipeline, clearly labelled | P5, P11 |

### Dashboard (brief §5.7)
| ID | Requirement | Phase |
|---|---|---|
| FR-UI1 | Encrypted packet waveform (sizes over time, coloured by direction) | P6 |
| FR-UI2 | Top-3 confidence bars + unknown state | P6 |
| FR-UI3 | Mode switch (0/1/2) + attacker switch | P6, P7, P9 |
| FR-UI4 | BO/TO gauges from live tunnel counters | P6, P7 |
| FR-UI5 | "What the observer can see" panel | P6 |
| FR-UI6 | Results view with experiment plots | P6, P10 |
| FR-UI7 | Judge site picker (fresh browser per visit) | P6, P11 |

### Evaluation & delivery (brief §5.6, §8, §9, §11)
| ID | Requirement | Phase |
|---|---|---|
| FR-E1 | One command regenerates every number and plot (JSON + PNG) from stored traces | P10 |
| FR-E2 | Experiments 1–4 (core) and 5 (stretch), per `EXPERIMENTS.md` | P4, P7, P9, P10, S2 |
| FR-E3 | Results write-up generated from harness output | P10 |
| FR-R1 | Preflight check script | P11 |
| FR-R2 | Fallback ladder + venue calibration workflow | P11 |
| FR-R3 | README: fresh-machine setup, collect, train, evaluate, demo, threat model, limitations | P11 |

## 7. Non-functional requirements
| ID | Requirement | How verified |
|---|---|---|
| NFR-1 | Inference < 100 ms after cutoff (target) | `results/perf/*.json` (P4, P5) |
| NFR-2 | Pages load normally in every mode (slower or bigger, but never broken) | live browser tests (P1, P7, P9) |
| NFR-3 | Mode switch takes effect without restarting the browser or tunnel; open downloads survive | integration test (P7) |
| NFR-4 | Demo works without venue internet (replay) and without Docker (host replay) | preflight + dry run (P11) |
| NFR-5 | Reproducible: fixed seeds, versioned segmenter/features, provenance in every result | clean-room run (P10) |
| NFR-6 | Readable on a projector from ~3 m | screenshots + dry run (P6, P11) |
| NFR-7 | Threat model enforced structurally and by tests | `tests/threat_model/` (P2, P4) |
| NFR-8 | Runs on one MacBook (Apple Silicon) with Docker Desktop | SETUP.md + preflight |

## 8. Honest-metrics policy (brief §0, §6.8)
- No expected, guessed or literature numbers are presented as our results. The UI shows "—" until a value has been measured.
- Every number in the dashboard, plots, README, write-up or slides comes from a `results/**.json` file with provenance.
- Results are labelled **LIVE** (collected through the real tunnel), **SIMULATED** (offline simulator) or **REPLAY** (recorded traces replayed).

## 9. Acceptance criteria (brief §11 → phases)
| Deliverable | Accepted when | Phase |
|---|---|---|
| Working tunnel, live Mode 0/1/2 switching, no breakage | integration + live tests green; Acts 1–3 rehearsed | P1, P7, P9 |
| Collector + clean, tagged dataset for all modes | dataset reports per mode; release archives uploaded | P3, P7, P9 |
| Shared feature extractor + threat-model test | `tests/threat_model/` green | P2, P4 |
| Trained models (RF + XGB), baseline and defense-aware per mode | registry entries + `configs/live.yaml` | P4, P7, P9 |
| Live inference + dashboard per brief §5.7 | Act 1–3 from the dashboard; screenshots | P5, P6 |
| Evaluation harness, one command, JSON + PNG | `make eval` from a clean clone reproduces outputs | P10 |
| README | fresh-machine instructions verified | P11 |
| Preflight + replay | preflight green; replay dry run | P11 |
| Short results write-up | `docs/RESULTS.md` generated from JSON | P10 |

## 10. Scope
- **Core:** two-ended tunnel, Modes 0/1/2, collector, tabular models, defense-aware evaluation (Exp 1–4), live dashboard, demo resilience.
- **Stretch (only after core works end to end):** S1 1D-CNN; S2 LLM track (Exp 5, self-hosted model); S3 information-theoretic leakage estimates and multi-tab.

## 11. Assumptions & constraints
- A single MacBook (Apple M4 Pro, 24 GB, macOS) runs everything. Client, exit and observer run in Docker Desktop (ADR-002).
- The browser is Playwright-bundled Chromium (ADR-011).
- One developer, the student, who writes no code: Claude Code builds it one phase per session.
- The venue network is unknown and may throttle or block, so the plan includes a calibration workflow and a replay fallback.

## 12. Key risks
| Risk | Mitigation |
|---|---|
| Docker Desktop networking distorts packet sizes | Phase 0 spike before any building; UTM VM fallback |
| Python asyncio SSL coalesces frames | Verify in P1; fall back to SSLObject + MemoryBIO |
| Sites change, block bots, or show consent walls | Probe + replace sites in P3; quarantine rules; re-collection by round |
| Headless vs headed browser traffic differs | Same binary and mode policy (ADR-011); parity check in P5 |
| Mode 2 too costly or too complex live | Offline simulator first (P8); choose feasible operating points |
| Venue network drift | Size/order-heavy features, timing-ablation result, calibration workflow (P11) |
| Collection time | Resumable background runs; optional parallel lanes (P3) |
