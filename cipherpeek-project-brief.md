# CipherPeek — Project Brief

**Encrypted-Traffic Side-Channel Fingerprinting & Traffic-Morphing Defense**

Team Secura · Cybersecurity Project Expo, Siddaganga Institute of Technology (SIT), Tumakuru
Venue: Project Lab (Barracuda Centre of Excellence), Dept. of CSE · Expo domain: **Privacy, Forensics and Awareness**

---

## 0. How to use this brief (read first, Claude Code)

This brief describes **what** CipherPeek must do, **why**, the research it rests on, the hard constraints, and the traps we already know about. It deliberately does **not** fix the architecture.

- Start in **plan mode**. Read the whole brief before proposing anything.
- Anything marked **MUST** is a hard requirement (usually because the demo or the threat model breaks without it). Anything marked **SUGGESTION** or "sketch" is a starting point you are free to replace with something better. Explain why if you do.
- Section 13 lists design decisions that are explicitly yours to make. Section 14 lists questions you should ask the team before writing code.
- Build in vertical slices: get one thing working end to end (browser → tunnel → capture → features → prediction) before widening any layer.
- Never present a guessed number as a result. Every number shown on the dashboard, in plots or in the report must come from our own measurements.

---

## 1. The pitch

Encryption (HTTPS, TLS 1.3, VPNs) hides **what** is inside packets, but not the **shape** of the traffic: packet sizes, directions, burst patterns and timing. That metadata is enough to tell which website someone is loading.

CipherPeek has two halves:

1. **Attack (Fingerprinter):** a passive observer that sees only encrypted tunnel traffic (no payloads, no DNS, no TLS SNI, no destination IPs) and uses machine learning to name the website being loaded, live.
2. **Defense (Traffic-Morphing Tunnel):** a shaping tunnel that pads, injects cover traffic and reshapes timing so the classifier fails, with measured bandwidth and latency costs. It is evaluated against an attacker that **retrains on defended traffic**, not just a naive one.

**~100-word summary (for the expo form):**
> Encryption like HTTPS and VPNs protects packet payloads, yet network metadata—packet sizes, directions, burst patterns, and inter-arrival timings—still leaks user activity. CipherPeek demonstrates a real-time website fingerprinting attack that identifies visited sites purely from encrypted traffic metadata without inspecting payloads, DNS, or TLS SNI, using machine learning trained on live packet traces. To counter this privacy threat, CipherPeek includes an active traffic-morphing proxy that pads packets, injects dummy traffic, and jitters timing. A live dashboard visualizes the attack, lets users toggle the defense in real time, and benchmarks accuracy reduction against latency and bandwidth overhead.

**Why it fits a Barracuda (network security vendor) lab:** enterprise firewalls and secure web gateways handle encrypted TLS 1.3 / QUIC traffic constantly. CipherPeek shows both sides: what a passive on-path observer can learn with zero decryption, why naive padding is not enough, and what a stronger defense costs.

---

## 2. What success looks like: the live demo

The finished product is a **live, judge-driven demo** (about 3 minutes), backed by reproducible experiments.

**Act 1: Undefended attack.** A judge picks any site from our monitored list and opens it in the demo browser. The dashboard streams the encrypted packet flow (sizes, directions, timing only) and names the site with a confidence score and top-3 list.

**Act 2: Naive padding fails.** Switch the tunnel to Mode 1 (naive padding). The baseline model gets confused. Then switch to the **defense-aware** model, which was retrained on padded traces, and it recognizes sites again, because total volume and burst structure still give them away.

**Act 3: Morphing wins.** Switch to Mode 2 (Chameleon-inspired morphing). Even the retrained attacker falls to near chance within a group of look-alike sites, while live gauges show the bandwidth overhead (BO) and time overhead (TO) being paid.

Mode switching **MUST** work live, without restarting the browser or the tunnel.

---

## 3. Research foundation

Use these to inform the design and evaluation. The team will cite them, so the citation details matter.

| Work | What we take from it | Citation status |
|---|---|---|
| **Chameleon**: "Robust Defense Against Tor Website Fingerprinting via Many-to-Many Traffic Morphing" (Cui et al., 2026) | Many-to-many morphing: each site maps to shared target templates, so many sites look like the same few patterns. Our plan uses a radix trie over packet-direction prefixes (+1 out / −1 in) to pick and track templates mid-flow. Evaluated on Tor; CipherPeek adapts the idea to a live HTTPS tunnel. | Paper exists. **Team must confirm the arXiv ID (planned: 2608.20160) and whether the original actually uses a radix trie.** If it doesn't, call ours "radix-trie template matching, inspired by Chameleon." |
| **Understanding the Privacy-Preserving Potential of HTTP/2 Against Webpage Fingerprinting** (arXiv:2609.05119) | Our evaluation discipline: a benchmarking blueprint combining practical attacks, information-theoretic leakage estimates and overhead measurement; tune each defense, find the strongest tuned attacker, measure residual leakage. | Found on arXiv. CCS 2026 venue **not confirmed**; cite by arXiv ID unless verified. |
| **Whisper Leak** (McDonald & Bar Or, Microsoft; arXiv:2511.03675, Nov 2025) | Streaming LLM responses over TLS leak prompt topics through packet sizes and timing; this motivates the optional LLM track. Several providers have since deployed mitigations. | Verified. |
| **PromptEcho**: "From Length to Content: Token-Length Side-Channel Attacks on LLM API Merged Outputs" (USENIX Security '26) | Even when tokens are merged into chunks, response chunk sizes leak enough to reconstruct parts of the **response** text. Supports the claim that naive LLM traffic shaping is not enough. | Verified. Note: this paper is about reconstructing response content; the ">98% AUPRC topic inference" figure belongs to Whisper Leak, so don't attribute it here. |
| **Maybenot** (arXiv:2304.09510) | Framework of probabilistic state machines for traffic-analysis defenses; used in production in Mullvad VPN's DAITA. Real-world proof that this class of defense ships. | Verified (well known). |
| **Lightening the Load** (Khajavi & Wang, NDSS 2026) | Cluster-based, lower-overhead provable WF defense mixing regularization and supersequences. Very close to how Mode 2 should group sites; worth reading before designing Mode 2. | Verified. |
| **Beyond a Single Perspective** (Deng et al., arXiv:2510.14283) | WF accuracy drops under realistic conditions: defenses, traffic drift, multi-tab, early-stage detection, open world. Use it to frame our honest limitations. | Verified. |
| Classic background: Wright et al. "Traffic Morphing" (NDSS 2009); Juarez et al. WTF-PAD (adaptive padding); Hayes & Danezis k-FP (feature set); Sirinam et al. Deep Fingerprinting (CCS 2018, 1D-CNN); Tamaraw / Walkie-Talkie (regularization / supersequences) | Feature ideas (k-FP), CNN architecture (DF), and the supersequence principle behind Mode 2. | Standard references. |

**Claims to avoid:** no "first ever" claims; no expected accuracy or overhead numbers presented as results.

---

## 4. Threat model (strict, enforced in code)

- **Observer position:** a passive on-path observer who sees **only the encrypted tunnel link** between the user's machine and the tunnel exit (like an ISP watching a VPN connection).
- **Observer sees per packet:** `(timestamp, direction, length)` and nothing else.
- **MUST NOT enter the dataset or the live classifier:** decrypted payloads, DNS queries, TLS SNI, HTTP headers, destination IPs or ports of the real websites, hostnames of any kind.
- **Enforcement:** the capture/feature path should be structurally unable to see forbidden fields (e.g. the capture filter only matches the tunnel connection, and the stored trace schema only has the three allowed columns). Add a test that proves it.
- **The user is protected** when the tunnel is in Mode 1/2; the observer is assumed to know CipherPeek exists and can retrain on its output (defense-aware / Kerckhoffs).

---

## 5. What needs to be built (capabilities, not a fixed design)

### 5.1 Shaping tunnel: client side + exit side

**MUST** be two-ended. Reasons:

1. You cannot pad or inject dummy data into a real TLS connection to a third-party site; the server rejects it. Padding and cover traffic only work **inside our own tunnel**, and the far end must remove them.
2. SOCKS5 carries the destination hostname in plaintext. The observed link must therefore be the encrypted tunnel, **not** the browser↔local-proxy hop.

Required behaviour:
- **Client side:** accepts the browser's connections (SOCKS5 or HTTP CONNECT; your call), multiplexes them over **one** encrypted connection to the exit, and applies the active defense mode.
- **Exit side:** decrypts, strips padding, discards dummy traffic, and opens the real connections to websites. Can run on a second laptop, a VM, or a container on the same laptop.
- **Framing:** some framing protocol inside the tunnel that distinguishes real data, padding and dummy traffic (e.g. typed, length-prefixed frames). Design is yours.
- **Live mode switching** via an API, without breaking open browser sessions.
- **Live counters** of real vs. sent bytes and added delay, to drive BO/TO gauges.
- **Zero browser breakage** in all modes: pages must load normally, just more slowly or with more bytes.

### 5.2 Defense modes

- **Mode 0 — Off:** plain encrypted tunnel, no shaping. Baseline.
- **Mode 1 — Naive padding:** pad every frame up to fixed size buckets (e.g. 512 B / 1024 B / MTU) and add uniform random dummy packets. It's supposed to look decent against a naive attacker and fail against a retrained one; that failure is part of the story.
- **Mode 2 — Chameleon-inspired morphing:** sites are grouped into anonymity sets; traffic from any site in a set is reshaped toward shared target templates, so sites in the same set become indistinguishable. A radix trie over packet-direction prefixes is the planned mechanism for choosing and tracking templates as the first packets go out.

Mode 2 design constraints you **MUST** respect:
- Shaping can only **add** bytes/packets and **delay**; it can never remove real data. So templates must "dominate" every member trace they cover (supersequence idea), and there must be a fallback when a live flow outgrows its template (e.g. extend with a regularized tail).
- If template choice depends on the site's own early traffic, that choice itself leaks which set the site is in. That's acceptable if stated honestly: the claim is "the attacker can't do better than about 1/K within a set of K sites," and set-level leakage is measured and reported.
- Expose the knobs: set size K, template pool size, delay budget. Experiments sweep them to produce the privacy-vs-overhead Pareto curve.
- Templates are built from **our own collected traces**.

### 5.3 Trace collector

- Automated browsing of the site list through the tunnel with a **clean browser state for every trace** (fresh profile or equivalent: no cache, cookies or service workers), and capture of the tunnel link only.
- Disable background noise: QUIC/HTTP3, component updates, Safe Browsing, sync/sign-in, prefetch where possible. Document what was disabled.
- Collects for every mode (0/1/2), tagged by site, mode, collection round, and network environment.
- Robust to failures (timeouts, captchas, consent pops): detect and discard bad traces rather than silently keeping them.
- Target dataset (adjust if justified): **12 monitored sites × ≥30 traces per mode**, plus **~20 unmonitored sites** for open-world evaluation. Site list lives in a config file the team can edit. Prefer sites whose landing pages are reasonably stable and don't require login.

### 5.4 Features & models

- One **deterministic feature extractor shared by training and live inference** (same code path, same cutoff rules).
- Tabular features in the spirit of k-FP: packet counts and byte totals per direction, size histograms, burst statistics, inter-arrival-time stats, cumulative-size curve samples, early-packet features. Roughly 60 features is the plan; your call.
- Fixed-length sequence representation (direction × size) for an optional 1D-CNN.
- Models: Random Forest and XGBoost are core; 1D-CNN (Deep-Fingerprinting style, PyTorch) is a stretch.
- Open-world: a confidence/rejection threshold so unmonitored sites come back as "unknown" instead of a wrong guess.
- Evaluation splits **by collection round**, not by random trace, to avoid leakage between near-identical traces. Stratified 5-fold CV.
- Prefer features robust to network changes (sizes, directions, ordering) over raw timing, because the demo network will differ from the training network.

### 5.5 Live inference

- Detects the start and end of a page load in the live tunnel stream (e.g. activity after idle; classify after the first N packets and/or after an idle gap). The rule must be identical to the one used to cut training traces.
- Returns top-3 predictions with confidence, plus "unknown" for open-world rejections, quickly enough to feel live (target < 100 ms per inference after the cutoff).
- Can hot-swap between the baseline model and the defense-aware model for each mode.

### 5.6 Evaluation harness

Reproducible scripts that regenerate every number and plot from stored traces, and output JSON + PNG. See section 8 for the experiments.

### 5.7 Dashboard (SOC-style live console)

Must show, live:
- An **encrypted packet waveform**: sizes over time, coloured by direction. This is the visual heart of the demo.
- **Top-3 predictions** with confidence bars, and an "unknown" state.
- **Mode switch** (0 / 1 / 2) and **attacker switch** (baseline vs. defense-aware).
- **BO and TO gauges** fed by the tunnel's live counters.
- A clear "**what the observer can see**" panel stating that it sees only (time, direction, length), with no DNS, SNI or IPs, to make the threat model visible to judges.
- A results view with the experiment plots (confusion matrices, accuracy-vs-overhead Pareto).

It should look like a polished security product, readable from a few metres away on a projector or laptop screen. The stack is yours (the plan assumed FastAPI + WebSockets + Chart.js).

---

## 6. Known pitfalls (handle all of these)

1. **Loopback MTU / TCP coalescing:** on `lo` the MTU is ~64 KB and TCP merges writes, so captured sizes are meaningless. Capture on an interface with a realistic MTU (~1500) — a second machine, a VM, or a container network. Disable Nagle (`TCP_NODELAY`) on the tunnel so frame sizes become packet sizes. Be aware of NIC offloads (TSO/GSO/GRO) affecting captured lengths; decide whether to disable them or capture where they don't apply.
2. **Browser background noise:** see 5.3. Unclean profiles fingerprint the browser's housekeeping, not the site.
3. **QUIC bypass:** make sure the browser isn't using HTTP/3 or doing anything that escapes the tunnel. Verify by checking that nothing except the tunnel leaves the client during a trace.
4. **Page-load segmentation:** the live cutoff rule must exactly match the training cutoff.
5. **Network drift:** the expo lab network will differ from wherever training data was collected. Support collecting a small calibration set on the venue network and quickly retraining or fine-tuning.
6. **Site drift:** sites change their content. Keep collection rounds tagged by date and allow re-collection.
7. **Overfitting via splits:** split by round, not by trace.
8. **Honest numbers:** never hard-code or display expected values; only measured ones.
9. **Demo resilience:** venue Wi-Fi may block or throttle. Plan a fallback (e.g. exit node on the same laptop in a container, and a replay mode that streams recorded traces through the same dashboard, clearly labelled "replay").

---

## 7. Metrics

- **Bandwidth overhead:** `BO = (bytes_defended − bytes_raw) / bytes_raw`
- **Time overhead:** `TO = (time_defended − time_raw) / time_raw` (e.g. page-load completion time)
- **Attack quality:** top-1 / top-3 accuracy, macro F1, confusion matrix; open-world precision–recall, AUPRC, FPR at 90% TPR.
- **Mode 2 specifics:** within-set accuracy vs. the 1/K chance baseline; set-level identification accuracy; optional residual leakage estimate (information-theoretic, per the HTTP/2 paper's blueprint).
- **LLM track (if built):** topic AUPRC per mode, time-to-first-token overhead.

---

## 8. Experiments

| # | Question | Data | Primary metrics |
|---|---|---|---|
| 1 | How accurately can sites be identified with zero decryption? | 12 sites, Mode 0, 5-fold CV split by round | Top-1/Top-3, macro F1, confusion matrix |
| 2 | Does naive padding survive an attacker who retrains on padded traces? | Same sites, Mode 1; baseline model (zero-shot) vs. retrained | Accuracy drop, then rebound; feature-importance shift |
| 3 | Does morphing hold against a retrained attacker, and at what cost? | Same sites, Mode 2; sweep K, template pool size, delay budget | Retrained F1 / within-set accuracy vs. 1/K; Pareto curve of privacy vs. BO and TO |
| 4 | Can the attacker separate monitored sites from background browsing? | 12 monitored + ~20 unmonitored | PR curve, AUPRC, FPR @ 90% TPR |
| 5 *(stretch)* | Can the same tunnel mask streaming-LLM prompt topics (Whisper Leak style)? | ~5 prompt categories × ~25 streamed responses per mode | Topic AUPRC per mode, TTFT overhead |

For experiment 5: commercial providers have added mitigations since Whisper Leak, so a **self-hosted streaming LLM endpoint behind TLS** (e.g. a local model server) may give a cleaner, cheaper and more reproducible baseline than a public API. Your call; explain it.

---

## 9. Demo choreography & fallback

- Pre-flight check script: tunnel up, exit reachable, capture running, models loaded, dashboard connected, a quick test load per mode.
- Judge-facing flow as in section 2.
- If the network fails: switch the exit to the local container; if that fails too, use the labelled replay mode.
- A short recorded backup video of the full demo.

---

## 10. Judge Q&A prep (answers must stay true to what we build)

- **"Doesn't DNS or SNI already reveal the site?"** On plain HTTPS, yes. Our threat model is an encrypted tunnel (VPN, corporate proxy, or DoH + ECH), where DNS, SNI and destination IPs are hidden. Our observer is locked to the tunnel and structurally can't read hostnames.
- **"Why didn't simple padding work?"** Bucket padding and random chaff keep a 1-to-1 link between a page and its total volume, burst structure and timing envelope. An attacker who retrains on padded traces learns that link again.
- **"How does morphing work mid-flow?"** We index real traffic templates in a radix trie over packet-direction prefixes. As the first packets go out, the trie narrows the candidate templates, and the flow is shaped toward a template shared by several sites, adding only padding and delay.
- **"Is the overhead practical?"** Constant-rate defenses can multiply bandwidth several times. Morphing toward realistic shared templates costs less, and we show the measured Pareto curve so an operator can choose the privacy/cost trade-off.
- **"What are the limits?"** Closed world of 12 sites; single-tab browsing; set-level leakage in Mode 2; results tied to our network and browser setup. (Being upfront about these scores points.)
- **"Why does this matter to Barracuda?"** Enterprise traffic is mostly TLS 1.3 and QUIC, including sensitive AI/LLM sessions. Understanding metadata side channels helps defenders protect confidential workflows from on-path surveillance and reason about what encrypted-traffic analytics can and can't see.

---

## 11. Deliverables & acceptance criteria

- **Working tunnel** (client + exit) with live Mode 0/1/2 switching and no browser breakage.
- **Collector** that produces clean, tagged traces for all modes, plus the stored dataset.
- **Feature extractor** shared by batch and live paths, with a test proving the threat-model constraint (only time, direction, length).
- **Trained models** (RF + XGBoost core; CNN stretch) with baseline and defense-aware variants per mode.
- **Live inference + dashboard** meeting section 5.7.
- **Evaluation harness** that regenerates every number and plot with one command, outputting JSON + PNG.
- **README:** setup on a fresh machine, how to collect, train, evaluate, and run the demo; the threat model; known limitations.
- **Pre-flight script** and **replay mode** for demo resilience.
- **Short write-up** of results (numbers only from the harness) the team can turn into a poster/slides.

---

## 12. Scope

**Core:** two-ended tunnel, Modes 0/1/2, collector, tabular models, defense-aware evaluation (experiments 1–4), live dashboard, demo resilience.
**Stretch, only after core works end to end:** 1D-CNN, LLM track (experiment 5), information-theoretic leakage estimates, multi-tab experiments.

---

## 13. Decisions that are yours to make (explain each)

- Overall architecture, process layout and how the components talk to each other.
- Tunnel transport and framing protocol; how multiplexing works; how the exit side is deployed (second machine, VM, container).
- Capture method (tshark, Scapy, raw sockets, or reading from the tunnel's own socket stats) as long as what is analysed equals what an external observer on that link would see.
- Mode 2 algorithm details: how sets are formed, how templates are built and stored, how the trie is keyed, the overflow fallback.
- Feature set, models and hyperparameter tuning approach.
- Page-load segmentation rule.
- Dashboard stack and visual design.
- Repo layout. A **non-binding sketch** from our planning:

```
cipherpeek/
├── proxy/        # client + exit tunnel, framing, defense modes, radix trie
├── collector/    # site lists, automated browsing + capture
├── features/     # shared feature extraction, sequence tensors
├── models/       # training (tabular, CNN), live inference
├── eval/         # defense-aware experiments, plots, reports
└── dashboard/    # backend API/WebSocket + SOC-style UI
```

---

## 14. Questions to ask the team before building

1. What OS(es) will the demo laptop(s) run? Is a Linux environment available (native, dual-boot or VM)? (tshark on Windows needs Npcap; container networking differs per OS.)
2. Will a second machine be available at the expo for the exit node, or must everything run on one laptop?
3. Which browser for the demo, and can it be fully automated (e.g. Playwright with Chromium)?
4. The exact 12 monitored sites and ~20 unmonitored sites (or should you propose a list?).
5. How many people are on the team, and should the work be split into parallel tracks?
6. Will the venue network be available beforehand to collect a calibration set?
7. Is there a GPU anywhere (only matters for the CNN stretch)?
8. Is the LLM track wanted at all, and if so, public API or self-hosted model?

---

## 15. Ethics & safety rules

- Capture **only our own traffic**, on our own machines, in our own tunnel. Never sniff other users on shared networks, including the expo network.
- Don't store payloads or anything identifying beyond the three allowed fields.
- Respect site terms: modest automated browsing rates, public landing pages only, no login-protected content.
- Frame the project as privacy awareness and defense evaluation (the expo domain), with the defense as the headline.

---

## 16. Glossary

- **WF (website fingerprinting):** identifying visited sites from encrypted traffic metadata.
- **Closed world / open world:** the attacker only sees monitored sites vs. also sees unknown background sites.
- **Defense-aware attacker:** an attacker retrained on traffic produced by the defense.
- **BO / TO:** bandwidth / time overhead (section 7).
- **Supersequence / template:** a target traffic pattern large enough to cover every site in its group, so they can all be shaped to look the same.
- **Anonymity set (K):** a group of sites shaped toward the same templates; best-case attacker accuracy within it is 1/K.

---

## 17. References

- Chameleon — Cui et al., 2026, "Chameleon: Robust Defense Against Tor Website Fingerprinting via Many-to-Many Traffic Morphing." *(confirm arXiv ID)*
- Understanding the Privacy-Preserving Potential of HTTP/2 Against Webpage Fingerprinting — https://arxiv.org/abs/2609.05119
- Whisper Leak — McDonald & Bar Or — https://arxiv.org/abs/2511.03675
- PromptEcho / From Length to Content (USENIX Security '26) — https://www.usenix.org/conference/usenixsecurity26/presentation/li-sijia
- NetEcho (LLM streaming side channels, defenses in the wild) — https://arxiv.org/abs/2510.25472
- Maybenot — https://arxiv.org/abs/2304.09510
- Lightening the Load (Khajavi & Wang, NDSS 2026) — https://arxiv.org/abs/2509.01046
- Beyond a Single Perspective (Deng et al.) — https://arxiv.org/abs/2510.14283
- Wright, Coull, Monrose — Traffic Morphing (NDSS 2009)
- Juarez et al. — Toward an Efficient Website Fingerprinting Defense (WTF-PAD) — https://arxiv.org/abs/1512.00524
- Hayes & Danezis — k-fingerprinting (USENIX Security 2016)
- Sirinam et al. — Deep Fingerprinting (ACM CCS 2018)
