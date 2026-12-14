# CipherPeek

**Encrypted-traffic side-channel fingerprinting & traffic-morphing defense.**
Team Secura · Cybersecurity Project Expo, Siddaganga Institute of Technology (SIT), Tumakuru · Domain: Privacy, Forensics and Awareness

Encryption hides *what* is inside packets, but not the *shape* of the traffic: packet sizes, directions and timing. CipherPeek shows both sides of that problem, live:

1. **Attack (the fingerprinter).** A passive observer sees only an encrypted tunnel's `(time, direction, length)` per packet: no payloads, DNS, SNI or destination IPs. It uses machine learning to name the website being loaded, while it loads.
2. **Defense (a traffic-morphing tunnel).** A two-ended tunnel that can shape its own traffic, switchable live:

   | Mode | What the tunnel does |
   |---|---|
   | 0 · Off | Plain encrypted tunnel (the baseline the attacker trains on) |
   | 1 · Padding | Every frame padded to one of three sizes, random dummy frames while data flows |
   | 2 · Morphing | Chameleon-inspired many-to-many morphing: look-alike sites share traffic templates, so a page load is reshaped into a template shared by its group (fixed-size cells on a 50 ms beat, at most 500 ms of delay) |

   Each defense is evaluated against an attacker that **retrains on defended traffic**, and its bandwidth and time costs are measured.

![The dashboard during Act 3](docs/screenshots/p11-kiosk-1920.png)

## Results

Every number lives in `results/` and is cited by file. **[`docs/RESULTS.md`](docs/RESULTS.md)** is generated from those files (never edited by hand), and **[`docs/POSTER_NOTES.md`](docs/POSTER_NOTES.md)** lists the key messages with the JSON pointer of each value. This README quotes no numbers.

Every result carries a label: **LIVE** (traces collected through the real tunnel), **SIMULATED** (the offline Mode 2 simulator) or **REPLAY** (recorded traces played through the live pipeline). One command regenerates every offline result from the stored traces (`make eval`), and a clean clone reproduced them (`results/repro/clean_room.json`).

## How it works

```
 browser ──SOCKS5──▶ tunnel client ══ one TLS 1.3 connection (the observed link) ══▶ tunnel exit ──▶ websites
 (headed Chromium)      :1080              ▲                                         (resolves DNS,
                                           │ (t, direction, length) only               talks HTTPS)
                                    observer: capture → segmenter → features → models → live verdicts
                                                                                            │
 operator ◀── SOC-style dashboard (console :8080) ◀────────────────────────────────────────┘
```

- **Tunnel** (`src/cipherpeek/tunnel`): asyncio client and exit, multiplexed streams over one TLS 1.3 connection with a pinned certificate, shaping engine with live mode switching at both ends (`docs/ARCHITECTURE.md` §4–§6).
- **Observer** (`capture`, `observer`): tshark on the tunnel interface only. The capture parser keeps three fields per packet and drops everything else. A streaming segmenter cuts page loads at a 2.5 s silence. An early guess (first 50 packets) comes while the page loads and a final one after the cut; their latency is measured in `results/perf/live_latency.json`.
- **Models** (`features`, `models`): one shared feature extractor (counts, bursts, cumulative-size curve, timing) feeding Random Forest / XGBoost open-world classifiers with an "unknown" threshold. Every split is leave-one-round-out.
- **Collector** (`collector`): Playwright Chromium through the tunnel, fresh profile per visit, recording armed with an opaque trace id. It is the same launcher the demo uses.
- **Console + dashboard** (`console`, `dashboard/web`): one WebSocket to the browser UI. It shows the waveform, what the observer sees, the verdict with ground truth (joined operator-side), BO/TO gauges, act presets, and a results view of every figure.

## Threat model in one paragraph

A passive eavesdropper sits on the link between the user's machine and the tunnel exit, like an ISP watching a VPN. For each packet it records **when**, **which way** and **how big**. DNS, SNI, HTTP headers and real destination IPs are inside the tunnel. This is enforced structurally (snaplen 96, a 3-column trace schema, import boundaries, a read-only observer container) and by `tests/threat_model/`, which fails if a hostname, IP, port or payload ever reaches a trace, feature, model, log or the observer's WebSocket. Details: [`docs/THREAT_MODEL.md`](docs/THREAT_MODEL.md).

## Fresh machine setup

Prerequisites: macOS on Apple Silicon (the project was built and measured there), [Docker Desktop](https://www.docker.com/products/docker-desktop/) running, `brew install git gh uv node`, and `gh auth login` (the datasets are GitHub release assets). Exact versions are in [`docs/SETUP.md`](docs/SETUP.md) §1.

```bash
git clone https://github.com/arunishrajput/cipherpeek.git && cd cipherpeek
make setup          # uv sync + Playwright Chromium
make test           # unit + threat-model tests, no stack needed
make doctor         # toolchain and Docker health
make restore-data   # every dataset release -> data/ (sha256-verified)
make eval           # trains the live models a fresh clone lacks, regenerates results/
                    #   (the first run also recomputes the Mode 2 sweep cache: allow ~30 min)
uv run cipherpeek mode2 build   # Mode 2 template books the tunnel loads (seconds; not in git)
make certs && make up   # tunnel client + exit + observer, returns once healthy (first build: minutes)
make web            # build the dashboard
make playlists      # replay playlists of the three acts
make console        # dashboard at http://127.0.0.1:8080 (keep this terminal open)
make preflight      # in a second terminal: PASS/FAIL, incl. one live page load per mode
```

## Running the demo

Follow **[`docs/DEMO_RUNBOOK.md`](docs/DEMO_RUNBOOK.md)**: the night-before checklist, the 5-minute script, the fallback ladder and the judge Q&A. In short:

- `make up` → `make console` → `make preflight`, then open `http://127.0.0.1:8080` full screen.
- The **Act** row sets each act's tunnel mode and attacker in one click. The judge picks a site, and a fresh browser loads it through the tunnel. **Reset for the next judge** returns to Act 1.
- No internet: `make up-offline` + Source → Replay (rung B). No Docker: `make replay-host` + `make console` (rung C). Replays are always labelled REPLAY.

## Collect, train, evaluate

| Step | Command |
|---|---|
| Collect a dataset (resumable) | `caffeinate -i ./scripts/collect_resilient.sh --env home-wifi --mode-tag m0 --rounds 5 --visits 6 --unmonitored-visits 2` |
| Dataset report / backup | `uv run cipherpeek data report --mode-tag m0` · `uv run cipherpeek data pack --mode-tag m0 --env home-wifi` |
| Train the live models | `uv run cipherpeek train --env home-wifi --mode-tag m0` (also `m1-62992b9a`, `m2-794bb4c0`), then `make up` |
| Every offline result | `make eval` → `results/`, `results/index.json`, `docs/RESULTS.md` |
| One experiment | `uv run cipherpeek eval exp1` (… `exp2`, `exp3`, `exp4`, `exp3-sim`, `latency`) |
| Venue calibration | `make calibrate ENV=<venue>` → `results/calibration/<venue>.json`, then `make calibrate-apply ENV=<venue>` or `make models-no-timing`, then `make up` |

Every command is listed in [`CLAUDE.md`](CLAUDE.md) (the command table), and the protocols are in [`docs/DATASET.md`](docs/DATASET.md) and [`docs/EXPERIMENTS.md`](docs/EXPERIMENTS.md).

## Limitations

- **A closed world of 12 monitored sites** in four look-alike groups, plus 20 background sites for the open world, all public landing pages. Accuracy is "on our dataset".
- **One network and one browser build.** The datasets were collected over the same phone hotspot with Playwright's Chromium, so the rounds measure variation within a session, not drift across networks. Venue calibration and a timing-free model are the tools for that, measured in `results/calibration/`.
- **Single-tab browsing.** One page load at a time. Background traffic from other tabs would blur the segments.
- **Mode 2 leaks the set by design**, and live morphing leaks more inside a set than the simulator predicted: traffic that outgrows its template still shows (`docs/RESULTS.md`, Exp 3). Sites in the template book are routed by destination at the user's own client, and the radix trie serves other sites.
- **Mode 2 is expensive:** each load lasts at least as long as its template, and bandwidth grows several-fold (measured in `results/exp3/`).
- **Not a deployable product.** It is a research demo on one machine (Docker Desktop on macOS). The tunnel is not hardened against active attackers.

## Ethics

CipherPeek captures only its own traffic, inside its own containers, on its own tunnel. It never sniffs the home or expo network, visits only public landing pages at modest rates, and stores only `(time, direction, length)` per packet plus visit metadata.

## Credits and citations

Built by Team Secura for the SIT Cybersecurity Project Expo. Papers are cited exactly as in [`docs/RESEARCH.md`](docs/RESEARCH.md); BibTeX is in [`docs/references.bib`](docs/references.bib).

- Mode 2 is **Chameleon-inspired many-to-many morphing with radix-trie template synchronisation**, adapted from Tor pluggable transports to an HTTPS tunnel. Yuwen Cui, Kai Wei, Kehan Shen, Ning Wang, Zhuo Lu, Yao Liu, Guangjing Wang. *Chameleon: Robust Defense Against Tor Website Fingerprinting via Many-to-Many Traffic Morphing.* arXiv:2608.20160 (2026).
- The evaluation discipline (strongest tuned attacker, calibrated defense parameters, overhead accounting): Bogdan Cebere, Prateek Kumar, Sylvain Chatel, Wouter Lueks, Christian Rossow. *Understanding the Privacy-Preserving Potential of HTTP/2 Against Webpage Fingerprinting.* ACM CCS 2026, pp. 7073–7087, DOI 10.1145/3830454.3846538.
- Grouping sites for lower-overhead defenses: Khajavi & Wang, *Lightening the Load*, NDSS 2026 (arXiv:2509.01046).
- WF under realistic conditions (our limitations): Deng et al., *Beyond a Single Perspective*, arXiv:2510.14283.
- Defenses in production: Pulls & Witwer, *Maybenot*, WPES '23 (DOI 10.1145/3603216.3624953).
- Classic background: Wright, Coull & Monrose, *Traffic Morphing* (NDSS 2009); Juarez et al., *WTF-PAD* (ESORICS 2016); Hayes & Danezis, *k-fingerprinting* (USENIX Security 2016); Panchenko et al., *CUMUL* (NDSS 2016); Sirinam et al., *Deep Fingerprinting* (ACM CCS 2018); Cai et al., *Tamaraw* (ACM CCS 2014); Wang & Goldberg, *Walkie-Talkie* (USENIX Security 2017).
- LLM side channels (context for future work): McDonald & Bar Or, *Whisper Leak*, arXiv:2511.03675; Li et al., *From Length to Content* (PromptEcho), USENIX Security 2026; Zhang et al., *NetEcho*, arXiv:2510.25472.

## Documentation

| Doc | What's in it |
|---|---|
| [`docs/DEMO_RUNBOOK.md`](docs/DEMO_RUNBOOK.md) | Demo script, fallback ladder, troubleshooting, judge Q&A |
| [`docs/RESULTS.md`](docs/RESULTS.md) | Every measured result (generated) |
| [`docs/POSTER_NOTES.md`](docs/POSTER_NOTES.md) | Poster and slide messages, numbers by reference |
| [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) | System design: topology, ports, framing, schemas, APIs |
| [`docs/THREAT_MODEL.md`](docs/THREAT_MODEL.md) | What the observer can and cannot see, and the tests that enforce it |
| [`docs/EXPERIMENTS.md`](docs/EXPERIMENTS.md) | Experiments, splits and metric definitions |
| [`docs/DATASET.md`](docs/DATASET.md) | Collection protocol, datasets, backup and restore |
| [`docs/DECISIONS.md`](docs/DECISIONS.md) | Architecture decision records |
| [`docs/RESEARCH.md`](docs/RESEARCH.md) | Research foundation and citation status |
| [`docs/SETUP.md`](docs/SETUP.md) | Machine setup and manual steps |
| [`docs/PRD.md`](docs/PRD.md) · [`docs/BUILD_PLAN.md`](docs/BUILD_PLAN.md) · [`PROGRESS.md`](PROGRESS.md) | Requirements, phase plan, build log |
