# CipherPeek — Research Foundation & Citations

> Implements brief §3 and §17. **Verification status** records what was checked, and when. Cite papers exactly as written here. No "first ever" claims, and no paper's numbers presented as ours.
>
> **Final citation pass (P10, 2026-12-14).** Every entry below was re-checked against a primary source: the arXiv API (title, authors, journal_ref, comments) and arXiv's BibTeX export for the preprints, the USENIX / NDSS paper pages (`citation_*` metadata) and Crossref (DOIs, pages) for published versions. The BibTeX for each paper is in `docs/references.bib` (key in the "BibTeX" column); `docs/RESULTS.md` lists the same references.

## 1. Core references

| Work | What we take from it | Citation | Status | BibTeX |
|---|---|---|---|---|
| **Chameleon: Robust Defense Against Tor Website Fingerprinting via Many-to-Many Traffic Morphing**: Yuwen Cui, Kai Wei, Kehan Shen, Ning Wang, Zhuo Lu, Yao Liu, Guangjing Wang (2026) | Many-to-many randomized morphing (sites share target traces); **radix-trie synchronisation over packet-direction prefixes** so endpoints agree on a morphing target mid-flow; normalized prefix matching; trace mutation. Evaluated on Tor (incl. a pluggable-transport bridge). CipherPeek adapts the idea to a live HTTPS tunnel | arXiv:2608.20160 [cs.CR] | ✅ Verified 2026-12-12 (arXiv abstract page). The radix trie **is** part of the original design, so we can say "radix-trie template synchronisation, adapted from Chameleon". Venue: arXiv preprint (no venue confirmed). **Full text read 2026-12-14 (v1 PDF) for ADR-007:** HiLoD candidate selection (Alg. 1), the trie over direction prefixes with z-score + ℓ2 normalized embeddings, synchronisation by a short dummy-packet signal, full-trace / cut-off / mutation morphing (Alg. 2). **P10:** arXiv v1 (2026-08-20), still no journal_ref. | `cui2026chameleon` |
| **Understanding the Privacy-Preserving Potential of HTTP/2 Against Webpage Fingerprinting**: Bogdan Cebere, Prateek Kumar, Sylvain Chatel, Wouter Lueks, Christian Rossow | Our **evaluation discipline**: calibrate defense parameters, find the strongest hyperparameter-tuned attacker, add information-theoretic leakage estimates, account for overhead | CCS '26 (Proc. 2026 ACM SIGSAC CCS, pp. 7073–7087), DOI 10.1145/3830454.3846538; arXiv:2609.05119 | ✅ Verified 2026-12-12 (arXiv journal-ref field). The brief's "CCS venue not confirmed" note is resolved. **P10:** journal_ref and DOI re-checked. | `cebere2026http2` |
| **Whisper Leak**: McDonald & Bar Or (Microsoft), Nov 2025 | Streaming LLM responses over TLS leak prompt topics through sizes and timing; motivates S2. Providers have since deployed mitigations | arXiv:2511.03675 | ✅ **P10:** arXiv metadata checked: "Whisper Leak: a side-channel attack on Large Language Models", Geoff McDonald and Jonathan Bar Or, 2025-11-05, no venue | `mcdonald2025whisperleak` |
| **PromptEcho / From Length to Content: Token-Length Side-Channel Attacks on LLM API Merged Outputs** (USENIX Security '26) | Even merged chunks leak enough to reconstruct parts of **response** text, so naive LLM shaping isn't enough | Sijia Li, Tianyu Cui, Miao Chen, Xinjie Lin, Zheyuan Gu, Xinhao Deng, Ke Xu, Qi Li. 35th USENIX Security Symposium (USENIX Security 26), pp. 2187–2206 | ✅ **P10:** USENIX presentation page checked (title, authors, pages; the abstract names the attack PromptEcho and describes response reconstruction). ⚠️ The ">98% AUPRC topic inference" figure belongs to **Whisper Leak**, not PromptEcho. | `li2026promptecho` |
| **Maybenot**: a framework of probabilistic state machines for traffic-analysis defenses; used in Mullvad VPN's DAITA | Shows that this class of defense ships in production | Tobias Pulls and Ethan Witwer. WPES '23, pp. 75–89, DOI 10.1145/3603216.3624953; arXiv:2304.09510 (v2, 2024, describes version 2 of the framework) | ✅ **P10:** Crossref (WPES '23) + arXiv metadata | `pulls2023maybenot` |
| **Lightening the Load**: Khajavi & Wang, NDSS 2026 | Cluster-based, lower-overhead provable WF defense mixing regularization and supersequences; closest to how Mode 2 groups sites (**read before ADR-007**) | NDSS 2026; arXiv:2509.01046 | ✅ Verified per brief. **Read 2026-12-14 (arXiv v2) for ADR-007:** (k, l)-diverse pattern-level anonymity sets, global-to-local Tamaraw parameters, early set detection at fixed "safe" timestamps (ECDIRE-style). **P10:** arXiv comment "NDSS'26". | `khajavi2026lightening` |
| **Beyond a Single Perspective**: Deng et al. | WF accuracy drops under realistic conditions (defenses, drift, multi-tab, early-stage, open world); frames our limitations honestly | arXiv:2510.14283 | ✅ **P10:** arXiv metadata (Xinhao Deng et al., 2025-10-16, no venue) | `deng2025beyond` |
| **NetEcho**: LLM streaming side channels, defenses in the wild | Context for S2 | arXiv:2510.25472 ("NetEcho: From Real-World Streaming Side-Channels to Full LLM Conversation Recovery", Zheng Zhang et al., 2025) | ✅ **P10:** arXiv metadata checked | `zhang2025netecho` |

## 2. Classic background
All re-checked in P10 (NDSS / USENIX paper pages, Crossref, arXiv).

| Work | Used for | BibTeX |
|---|---|---|
| Wright, Coull, Monrose — *Traffic Morphing: An Efficient Defense Against Statistical Traffic Analysis* (NDSS 2009) | The morphing idea (one distribution → another) | `wright2009morphing` |
| Juarez, Imani, Perry, Diaz, Wright — *Toward an Efficient Website Fingerprinting Defense* (WTF-PAD), ESORICS 2016, LNCS pp. 27–46; arXiv:1512.00524 | Adaptive padding; cover traffic only while active | `juarez2016wtfpad` |
| Hayes & Danezis — *k-fingerprinting: A Robust Scalable Website Fingerprinting Technique* (USENIX Security 2016, pp. 1187–1203) | Feature-set inspiration (counts, bursts, timing, concentration) | `hayes2016kfp` |
| Sirinam, Imani, Juarez, Wright — *Deep Fingerprinting* (ACM CCS 2018, pp. 1928–1943) | 1D-CNN architecture (stretch S1) | `sirinam2018df` |
| Tamaraw: Cai, Nithyanand, Wang, Johnson, Goldberg — *A Systematic Approach to Developing and Evaluating Website Fingerprinting Defenses* (ACM CCS 2014, pp. 227–238). Walkie-Talkie: Wang & Goldberg (USENIX Security 2017, pp. 1375–1390) | Regularization and supersequence principles behind Mode 2 templates and the overflow tail | `cai2014tamaraw`, `wang2017walkietalkie` |
| Panchenko et al. — CUMUL: *Website Fingerprinting at Internet Scale* (NDSS 2016) | Cumulative-size curve features (sampled cumulative sums) | `panchenko2016cumul` |

## 3. Ideas noted for later (not committed scope)
- **Defense-aware autoencoder (DAAE) attacks.** Chameleon reports that robustness to adversarial training doesn't imply robustness to DAAE-based attackers. A DAAE-style attacker could be a future stretch for strengthening our attacker. It is not in the current plan.

## 4. How to cite in our materials
- Name Mode 2 "**Chameleon-inspired many-to-many morphing with radix-trie template synchronisation**", and say it is adapted from Tor pluggable transports to an HTTPS tunnel.
- When mentioning any paper's results, attribute them explicitly ("Chameleon reports…") and never mix them with our numbers.
- BibTeX entries are in `docs/references.bib` (P10, written from the sources above, not generated by a tool). The final citation check ran in P10 (2026-12-14); re-check any entry whose status says "no venue" before citing it, in case a venue has been announced since.
