# CipherPeek

**Website fingerprinting on encrypted traffic, and a traffic-morphing tunnel that defends against it.**

Encryption hides *what* is inside your packets. It does not hide their *shape*: how big they are, which way they go and when they arrive. CipherPeek measures how much that shape gives away, and what it costs to hide it.

- **The attack.** A passive observer on an encrypted tunnel sees only `(time, direction, length)` per packet. No payloads, DNS, SNI or destination IPs. Machine learning names the website while it loads.
- **The defense.** A two-ended tunnel reshapes its own traffic, with three modes you can switch live.
- **The test.** Each defense faces an attacker that **retrains on the defended traffic**, and its bandwidth and time costs are measured.

![The dashboard naming a page load from packet sizes, directions and timing alone](docs/screenshots/replay-act1-1920x1080.png)

*The live dashboard, here replaying a recorded page load. Replays always carry the REPLAY banner.*

## Results

Twelve sites, closed world, so a blind guess is right 0.083 of the time. Accuracy is the mean ± standard deviation over held-out collection rounds.

| Tunnel mode | Attacker | Top-1 accuracy | Extra bandwidth | Extra page-load time |
|---|---|---|---|---|
| **0 · Off** | trained on Mode 0 | 1.000 ± 0.000 | reference | reference |
| **1 · Padding** | not retrained | 0.528 ± 0.029 | +48 % | -1 % |
| **1 · Padding** | retrained on Mode 1 | 0.989 ± 0.015 | +48 % | -1 % |
| **2 · Morphing** | retrained on Mode 2 | 0.556 ± 0.069 | +682 % | +54 % |

1. **Without a defense, the shape is a fingerprint.** On this dataset the observer named every load correctly.
2. **Simple padding only fools an attacker who doesn't adapt.** After retraining on padded traffic, accuracy is almost fully back.
3. **Morphing holds up better, at a real price.** Sites share traffic templates in groups of three. The attacker still finds the right group every time, which is by design. Inside the group it scores 0.556, where chance is 0.333.

These are LIVE measurements through the real tunnel, on one network and one browser build. They are not general accuracy claims. Every result, including the open-world test, the simulated parameter sweep and the per-site breakdown, is in **[docs/RESULTS.md](docs/RESULTS.md)**. That page is generated from the JSON in [`results/`](results/), and a unit test checks the table above against the same files.

| Padding: accuracy drops, then rebounds | Morphing: privacy against bandwidth |
|---|---|
| ![Accuracy under Mode 1 for a static and a retrained attacker](results/exp2/accuracy_drop_rebound.png) | ![Live and simulated Mode 2 operating points](results/exp3/pareto_live_vs_sim.png) |

## How it works

```mermaid
flowchart LR
    B["Browser<br/>(Chromium)"] -- SOCKS5 --> C["Tunnel client<br/>shapes traffic"]
    C == "one TLS 1.3 connection" ==> E["Tunnel exit<br/>removes padding"]
    E -- HTTPS --> W["Websites"]
    C -. "time, direction, length" .-> O["Observer<br/>capture, segment, classify"]
    O -- verdicts --> D["Dashboard"]
    D -- "mode and attacker switches" --> C
```

| Mode | What the tunnel does |
|---|---|
| **0 · Off** | Plain encrypted tunnel. This is the baseline the attacker trains on. |
| **1 · Padding** | Pads every frame to one of three sizes and adds random dummy frames while data flows. |
| **2 · Morphing** | Look-alike sites share traffic templates. Each load is reshaped into one of its group's templates, sent as fixed-size cells on a 50 ms beat with a 500 ms delay budget. |

| Part | Code | Role |
|---|---|---|
| Tunnel | `src/cipherpeek/tunnel`, `morph` | Client and exit over one TLS 1.3 connection with a pinned certificate. Both ends switch modes live. |
| Observer | `capture`, `observer` | Keeps three fields per packet, cuts page loads at 2.5 s of silence, and gives an early and a final verdict. |
| Models | `features`, `models` | One feature extractor for training and live use. Random Forest and XGBoost, with an "unknown" answer for unfamiliar sites. |
| Collector | `collector` | Automated browsing with a fresh profile per visit, and quality checks on every trace. |
| Evaluation | `eval` | One command regenerates every offline number and figure. |
| Dashboard | `console`, `dashboard/web` | Live waveform, verdicts against ground truth, overhead gauges and all results. |

The full design is in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), and the reasons behind it are in [docs/DECISIONS.md](docs/DECISIONS.md).

## Threat model

The observer is a passive eavesdropper between the user and the tunnel exit, like an internet provider watching a VPN connection. It knows CipherPeek exists and can retrain on its output.

The limit on what it sees is enforced in code, not by convention: packets are truncated at capture, traces have exactly three columns, and the observer container is read-only. The tests in `tests/threat_model/` fail if a hostname, IP, port or payload ever reaches a trace, feature, model, log or the observer's output. See [docs/THREAT_MODEL.md](docs/THREAT_MODEL.md).

## Getting started

You need macOS on Apple Silicon (where the project was built and measured), [Docker Desktop](https://www.docker.com/products/docker-desktop/), and:

```bash
brew install git gh uv node
gh auth login                 # the datasets are GitHub release assets
```

**1. Install and test**

```bash
git clone https://github.com/arunishrajput/cipherpeek.git && cd cipherpeek
make setup                    # Python environment + Chromium
make test                     # unit and threat-model tests, no Docker needed
make doctor                   # checks the toolchain and Docker
```

**2. Restore the data and build the models**

```bash
make restore-data             # downloads every dataset release, sha256-verified
make eval                     # trains the models and regenerates results/ (about 30 min the first time)
uv run cipherpeek mode2 build # morphing templates the tunnel loads
```

**3. Run it**

```bash
make up                       # tunnel client, exit and observer in Docker
make web                      # builds the dashboard
make console                  # http://127.0.0.1:8080 (keep this terminal open)
make preflight                # in a second terminal: PASS or FAIL per check
```

Pick a site on the dashboard and watch the observer guess it. The **Act** buttons step through the story: no defense, padding, then morphing.

**No Docker or no internet?** Replay recorded traces through the same pipeline:

```bash
make playlists && make web
make replay-host ACT=act1     # terminal 1
make console                  # terminal 2
```

The guided walkthrough, troubleshooting and common questions are in [docs/DEMO_RUNBOOK.md](docs/DEMO_RUNBOOK.md).

## Reproducing and extending

| Goal | Command |
|---|---|
| Regenerate every offline result | `make eval` |
| Run one experiment | `uv run cipherpeek eval exp1` (also `exp2`, `exp3`, `exp4`, `exp3-sim`, `latency`) |
| Check reproducibility from a clean clone | `uv run cipherpeek eval clean-room` |
| Collect a new dataset (resumable) | `uv run cipherpeek collect run --env <env> --mode-tag m0 --rounds 5 --visits 6` |
| Train the live models | `uv run cipherpeek train --env home-wifi --mode-tag m0`, then `make up` |
| Adapt to another network | `make calibrate ENV=<env>` |
| Lint and test | `make lint test` (add `make test-int` for the Docker stack) |

A clean clone reproduced every compared result file exactly: see [`results/repro/clean_room.json`](results/repro/clean_room.json). Protocols are in [docs/EXPERIMENTS.md](docs/EXPERIMENTS.md) and [docs/DATASET.md](docs/DATASET.md). `make help` lists all targets, and [CLAUDE.md](CLAUDE.md) has the full command reference.

## Limitations

- **Small world.** Twelve monitored sites and twenty background sites, all public landing pages.
- **One setting.** One network, one browser build, one tab at a time. Rounds measure variation within a session, not drift over weeks.
- **Morphing leaks the group by design,** and it leaks more inside the group live than the simulator predicted. Traffic that outgrows its template still shows.
- **Morphing is expensive.** Bandwidth grows several-fold, and each load lasts at least as long as its template.
- **Research code, not a VPN.** The tunnel isn't hardened against active attackers.

## Ethics

CipherPeek captures only its own traffic, inside its own containers. It never sniffs a shared network, visits only public pages at modest rates, and stores only time, direction and length per packet plus visit metadata.

## Documentation

| Document | Contents |
|---|---|
| [RESULTS](docs/RESULTS.md) | Every measured result (generated) |
| [ARCHITECTURE](docs/ARCHITECTURE.md) | Topology, framing, schemas and APIs |
| [THREAT_MODEL](docs/THREAT_MODEL.md) | What the observer can see, and the tests that enforce it |
| [EXPERIMENTS](docs/EXPERIMENTS.md) · [DATASET](docs/DATASET.md) | Protocols, metrics, data collection and restore |
| [DECISIONS](docs/DECISIONS.md) | Architecture decision records |
| [DEMO_RUNBOOK](docs/DEMO_RUNBOOK.md) · [SETUP](docs/SETUP.md) | Running the demo, machine setup and troubleshooting |
| [RESEARCH](docs/RESEARCH.md) | Papers this builds on, with citation status |
| [video/](video/README.md) | Source of the 3-minute narrated explainer |
| [PRD](docs/PRD.md) · [BUILD_PLAN](docs/BUILD_PLAN.md) · [PROGRESS](PROGRESS.md) | Requirements, plan and build log |

## References

Mode 2 is **Chameleon-inspired many-to-many morphing with radix-trie template synchronisation**, adapted from Tor pluggable transports to an HTTPS tunnel. BibTeX for everything below is in [docs/references.bib](docs/references.bib).

- **Morphing:** Cui et al., *Chameleon: Robust Defense Against Tor Website Fingerprinting via Many-to-Many Traffic Morphing*, arXiv:2608.20160 (2026). Wright, Coull & Monrose, *Traffic Morphing*, NDSS 2009.
- **Evaluation discipline:** Cebere et al., *Understanding the Privacy-Preserving Potential of HTTP/2 Against Webpage Fingerprinting*, ACM CCS 2026, DOI 10.1145/3830454.3846538.
- **Attacks:** Hayes & Danezis, *k-fingerprinting*, USENIX Security 2016. Panchenko et al., *CUMUL*, NDSS 2016. Sirinam et al., *Deep Fingerprinting*, ACM CCS 2018. Deng et al., *Beyond a Single Perspective*, arXiv:2510.14283.
- **Defenses:** Cai et al., *Tamaraw*, ACM CCS 2014. Juarez et al., *WTF-PAD*, ESORICS 2016. Wang & Goldberg, *Walkie-Talkie*, USENIX Security 2017. Pulls & Witwer, *Maybenot*, WPES '23, DOI 10.1145/3603216.3624953. Khajavi & Wang, *Lightening the Load*, NDSS 2026, arXiv:2509.01046.
- **LLM side channels (future work):** McDonald & Bar Or, *Whisper Leak*, arXiv:2511.03675. Li et al., *From Length to Content* (PromptEcho), USENIX Security 2026. Zhang et al., *NetEcho*, arXiv:2510.25472.
