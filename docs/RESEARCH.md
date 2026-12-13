# CipherPeek — Research Foundation & Citations

> Implements brief §3 and §17. **Verification status** records what was checked, and when. Cite papers exactly as written here. No "first ever" claims, and no paper's numbers presented as ours.

## 1. Core references

| Work | What we take from it | Citation | Status |
|---|---|---|---|
| **Chameleon: Robust Defense Against Tor Website Fingerprinting via Many-to-Many Traffic Morphing**: Yuwen Cui, Kai Wei, Kehan Shen, Ning Wang, Zhuo Lu, Yao Liu, Guangjing Wang (2026) | Many-to-many randomized morphing (sites share target traces); **radix-trie synchronisation over packet-direction prefixes** so endpoints agree on a morphing target mid-flow; normalized prefix matching; trace mutation. Evaluated on Tor (incl. a pluggable-transport bridge). CipherPeek adapts the idea to a live HTTPS tunnel | arXiv:2608.20160 [cs.CR] | ✅ Verified 2026-12-12 (arXiv abstract page). The radix trie **is** part of the original design, so we can say "radix-trie template synchronisation, adapted from Chameleon". Venue: arXiv preprint (no venue confirmed). **Full text read 2026-12-14 (v1 PDF) for ADR-007:** HiLoD candidate selection (Alg. 1), the trie over direction prefixes with z-score + ℓ2 normalized embeddings, synchronisation by a short dummy-packet signal, full-trace / cut-off / mutation morphing (Alg. 2). |
| **Understanding the Privacy-Preserving Potential of HTTP/2 Against Webpage Fingerprinting**: Bogdan Cebere, Prateek Kumar, Sylvain Chatel, Wouter Lueks, Christian Rossow | Our **evaluation discipline**: calibrate defense parameters, find the strongest hyperparameter-tuned attacker, add information-theoretic leakage estimates, account for overhead | CCS '26 (Proc. 2026 ACM SIGSAC CCS, pp. 7073–7087), DOI 10.1145/3830454.3846538; arXiv:2609.05119 | ✅ Verified 2026-12-12 (arXiv journal-ref field). The brief's "CCS venue not confirmed" note is resolved. |
| **Whisper Leak**: McDonald & Bar Or (Microsoft), Nov 2025 | Streaming LLM responses over TLS leak prompt topics through sizes and timing; motivates S2. Providers have since deployed mitigations | arXiv:2511.03675 | ✅ Verified per brief (not re-checked this session) |
| **PromptEcho / From Length to Content: Token-Length Side-Channel Attacks on LLM API Merged Outputs** (USENIX Security '26) | Even merged chunks leak enough to reconstruct parts of **response** text, so naive LLM shaping isn't enough | USENIX Security '26 (presentation page in brief §17) | ✅ Verified per brief. ⚠️ The ">98% AUPRC topic inference" figure belongs to **Whisper Leak**, not PromptEcho. |
| **Maybenot**: a framework of probabilistic state machines for traffic-analysis defenses; used in Mullvad VPN's DAITA | Shows that this class of defense ships in production | arXiv:2304.09510 | ✅ Verified per brief |
| **Lightening the Load**: Khajavi & Wang, NDSS 2026 | Cluster-based, lower-overhead provable WF defense mixing regularization and supersequences; closest to how Mode 2 groups sites (**read before ADR-007**) | NDSS 2026; arXiv:2509.01046 | ✅ Verified per brief. **Read 2026-12-14 (arXiv v2) for ADR-007:** (k, l)-diverse pattern-level anonymity sets, global-to-local Tamaraw parameters, early set detection at fixed "safe" timestamps (ECDIRE-style). |
| **Beyond a Single Perspective**: Deng et al. | WF accuracy drops under realistic conditions (defenses, drift, multi-tab, early-stage, open world); frames our limitations honestly | arXiv:2510.14283 | ✅ Verified per brief |
| **NetEcho**: LLM streaming side channels, defenses in the wild | Context for S2 | arXiv:2510.25472 | Listed in brief §17; not re-checked |

## 2. Classic background
| Work | Used for |
|---|---|
| Wright, Coull, Monrose — *Traffic Morphing* (NDSS 2009) | The morphing idea (one distribution → another) |
| Juarez et al. — *Toward an Efficient Website Fingerprinting Defense* (WTF-PAD), arXiv:1512.00524 | Adaptive padding; cover traffic only while active |
| Hayes & Danezis — *k-fingerprinting* (USENIX Security 2016) | Feature-set inspiration (counts, bursts, timing, concentration) |
| Sirinam et al. — *Deep Fingerprinting* (ACM CCS 2018) | 1D-CNN architecture (stretch S1) |
| Tamaraw / Walkie-Talkie | Regularization and supersequence principles behind Mode 2 templates and the overflow tail |
| Panchenko et al. — CUMUL (NDSS 2016) | Cumulative-size curve features (sampled cumulative sums) |

## 3. Ideas noted for later (not committed scope)
- **Defense-aware autoencoder (DAAE) attacks.** Chameleon reports that robustness to adversarial training doesn't imply robustness to DAAE-based attackers. A DAAE-style attacker could be a future stretch for strengthening our attacker. It is not in the current plan.

## 4. How to cite in our materials
- Name Mode 2 "**Chameleon-inspired many-to-many morphing with radix-trie template synchronisation**", and say it is adapted from Tor pluggable transports to an HTTPS tunnel.
- When mentioning any paper's results, attribute them explicitly ("Chameleon reports…") and never mix them with our numbers.
- BibTeX entries are generated in Phase 10 (`docs/references.bib`), and a final citation check runs in that phase.
