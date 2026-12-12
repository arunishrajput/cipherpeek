# CipherPeek

**Encrypted-traffic side-channel fingerprinting & traffic-morphing defense.**
Team Secura · Cybersecurity Project Expo, Siddaganga Institute of Technology (SIT), Tumakuru · Domain: Privacy, Forensics and Awareness

Encryption hides *what* is inside packets, but not the *shape* of the traffic: packet sizes, directions and timing. CipherPeek shows both sides of that problem:

1. **Attack (Fingerprinter).** A passive observer that sees only an encrypted tunnel's `(time, direction, length)` metadata, with no payloads, DNS, SNI or destination IPs. It uses machine learning to name the website being loaded, live.
2. **Defense (Traffic-Morphing Tunnel).** A two-ended shaping tunnel that pads, injects cover traffic and reshapes timing so the classifier fails. Its bandwidth and latency costs are measured, and it is evaluated against an attacker that **retrains on defended traffic**.

> **Status:** in development. See [`PROGRESS.md`](PROGRESS.md).
> This README gets its final form (setup, collection, training, evaluation, demo) in Phase 11.

## Documentation
| Doc | What's in it |
|---|---|
| [`docs/PRD.md`](docs/PRD.md) | Requirements and acceptance criteria |
| [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) | System design |
| [`docs/THREAT_MODEL.md`](docs/THREAT_MODEL.md) | What the observer can and cannot see, and how that is enforced |
| [`docs/BUILD_PLAN.md`](docs/BUILD_PLAN.md) | Phase-by-phase build plan |
| [`docs/EXPERIMENTS.md`](docs/EXPERIMENTS.md) | Experiments and metric definitions |
| [`docs/DATASET.md`](docs/DATASET.md) | Data collection protocol |
| [`docs/DECISIONS.md`](docs/DECISIONS.md) | Architecture decision records |
| [`docs/RESEARCH.md`](docs/RESEARCH.md) | Research foundation and citations |
| [`docs/SETUP.md`](docs/SETUP.md) | Machine setup |
| [`docs/DEMO_RUNBOOK.md`](docs/DEMO_RUNBOOK.md) | Live demo script |

## Ethics
CipherPeek captures only its own traffic, inside its own tunnel, on its own machines. It never sniffs other users or shared networks, and stores only `(time, direction, length)`.
