# CipherPeek — Threat Model

> Written to be readable by judges as well as builders. Implements brief §4 and §15.
> **Rule for builders:** if you're unsure whether something is allowed into the observer path, it isn't.

## 1. One-paragraph summary
A **passive** eavesdropper sits on the link between the user's machine and the tunnel exit, much like an ISP watching a VPN connection. For each packet it can record three things: **when** it was seen, **which direction** it went, and **how long** it was. It cannot decrypt anything, and the DNS lookups, TLS SNI, HTTP headers and real destination IPs are all hidden inside the tunnel. CipherPeek shows that those three fields are still enough to recognise which website is being loaded, then shows a defense that breaks the attack. The defense is tested against an attacker who knows how it works and retrains on its output.

## 2. Parties
| Party | Role | Trust |
|---|---|---|
| User | Browses through the CipherPeek tunnel | Protected party |
| Tunnel client + exit | Our two-ended tunnel; the exit decrypts and talks to websites | Trusted (operated by the user) |
| **Observer (attacker)** | Passive, on the client↔exit link | Adversary |
| Websites | Ordinary third-party HTTPS sites | Out of scope (they see the exit's IP) |

## 3. Observer position
```
 user's machine ──[ encrypted tunnel link: 1 TLS 1.3 connection ]── tunnel exit ── internet
                      ▲
                      └─ observer taps here (in CipherPeek: tcpdump on the client's tunnelnet interface)
```
The observer **does not** see the browser↔SOCKS hop, which is local to the user's machine and carries hostnames in plaintext. That is exactly why the observed link must be the encrypted tunnel (brief §5.1).

## 4. What the observer gets
| Field | Allowed? | Notes |
|---|---|---|
| `t` — capture time (relative, seconds) | ✅ | Absolute timestamps are converted to trace-relative ones |
| `direction` — +1 out / −1 in | ✅ | Derived from the tunnel's own endpoints, then the IPs are discarded |
| `length` — TCP payload bytes | ✅ | ADR-005 |
| Decrypted payloads | ❌ | Never decrypted on the observer side; snaplen 96 means payload bytes are never even copied |
| DNS queries / answers | ❌ | Resolved at the exit, inside the tunnel |
| TLS SNI / certificates of real sites | ❌ | Inside the tunnel |
| HTTP headers / URLs | ❌ | Inside the tunnel |
| Real sites' IPs / ports | ❌ | Only the exit knows them |
| Hostnames of any kind | ❌ | Never in traces, features, models, observer logs or observer WS messages |
| Tunnel endpoint IPs | ⚠️ used once | Only to compute direction inside the capture parser; never stored or emitted |
| Site labels | Training only | Ground truth from the *collector*, stored in a separate index the observer never reads |

## 5. Structural enforcement (the observer *can't*, not just *doesn't*)
1. **Capture scope:** the capture process (`tcpdump`, parsed by `tshark`) listens only on the tunnelnet interface, with the BPF filter `tcp and host <exit> and port 8443`. Other interfaces (including the SOCKS hop on frontnet) are never opened. The observer container's root filesystem is read-only, and it writes only trace files under `data/`.
2. **Snaplen 96:** payload bytes are never copied into the capture process.
3. **Immediate projection:** the parser turns each packet into `PacketEvent(t, direction, length)` and drops everything else. This is the *only* type that crosses the capture boundary (`cipherpeek.capture` public API).
4. **Schema:** trace files have exactly the columns `t, direction, length`. `tracestore` refuses to write or read anything else.
5. **Import boundaries:** `features`, `models` and `observer` cannot import `tunnel`, `collector` or `console`. Only `capture` touches tshark output, IP addresses or capture tools. The label index reader (`common.index`) is reachable from `models` (training) but not from `capture`, `features` or `observer`.
6. **No labels in the observer:** the collector arms recording with an opaque `trace_id` and a path that contains no site name. The observer never sees labels or hostnames. Replay (P5) gets a playlist of trace paths only (`traces/<env>/<tag>/<round>/<id>.parquet`, strict schema); operator-side tools read the index and write it. The observer's predictions are its own guesses (model class names, which contain no dots), never ground truth. The dashboard (P6) shows ground truth beside the guess, but the console joins it on its own side (visit site, replay trace id → index) and sends the observer only model/source switches, which carry no labels. From P7 the console also tags the demo browser's traffic after its page load (`kind: after`, ADR-016), again only on its own side.
7. **Out-of-band operator data:** tunnel counters, mode and Mode 2 template ids travel over the control and stats APIs (host-local ports), **not** over the observed link, and never enter the observer pipeline.
8. **Logs:** observer logs contain only counts, timings and the three fields. Messages from the capture tools are stripped of IPv4 addresses before they are logged.

## 6. Tests that prove it (`tests/threat_model/`)
| Test | Proves | Phase |
|---|---|---|
| `test_schema.py` | `PacketEvent` has exactly (t, direction, length); stored traces have exactly those 3 columns; extra columns are rejected | P2 |
| `test_import_boundaries.py` | AST scan + fresh-interpreter import check: forbidden imports absent from `features`/`models`/`observer`/`capture`, even transitively; only `capture` handles IP addresses or names capture tools | P2 |
| `test_capture_filter.py` (integration) | The capture runs on the tunnel iface with the tunnel BPF; observed events equal an independent dumpcap capture of the tunnel packet for packet; SOCKS-hop and API traffic on other interfaces changes nothing | P2 |
| `test_hostname_never_observed.py` (integration) | A marker hostname (a full page load), a random URL path and a random unresolvable hostname, all sent through the tunnel, never appear in trace files, observer logs, WS output or API answers; neither do the tunnel endpoint IPs | P2 |
| `test_import_boundaries.py` (label index) | `capture`, `features` and `observer` never import `cipherpeek.common.index` (the labels), statically or transitively | P4 |
| `test_feature_inputs.py` | `extract`, `truncate` and `to_sequence` accept only the 3-column trace array: extra fields (address, payload, host), other layouts, DataFrames and event lists are refused; their signatures take only the trace | P4 |
| `test_no_forbidden_in_artifacts.py` | No host from `configs/sites.yaml` (URLs, final hosts, spares; with and without `www.`) and no URL pattern appears in results JSON, `configs/live.yaml`, model meta or model pickles, or in feature caches (decoded), and (P8) in the Mode 2 sets and template books under `artifacts/mode2/`; site *labels* have no dots | P4 (P8) |
| `test_replay_label_free.py` | A replay playlist's schema holds trace paths only (no label/host fields); items can only name OK trace files under `data/traces/`; the operator-side writer drops the labels its caller knows. The import checks above also cover the P5 observer modules (`inference`, `replay`): none reaches the label index | P5 |
| `test_import_boundaries.py` (P8 addition) | `cipherpeek.morph` (Mode 2 sets and template books, built from labels) is operator-side: the observer path never imports it | P8 |
| `test_console_label_free.py` | The console (P6) never hands the observer a label, URL or host: every judge visit the picker can start plus attacker/source switches send the observer only `/model` and `/source` bodies with allowed keys and no site label (mutation-checked); the packets it forwards to the UI are `[t, direction, length]` only | P6 |

These tests are never weakened to make a feature pass (CLAUDE.md hard rule 1).

## 7. Attacker knowledge (Kerckhoffs) & what we claim
- The attacker knows CipherPeek exists, knows every mode's algorithm and parameters, and can generate their own defended traffic. That is why we always evaluate a **defense-aware attacker** retrained on each mode's traces (Exp 2, Exp 3).
- The attacker is tuned: for each defense we report the strongest hyperparameter-tuned model we found, following the blueprint of the HTTP/2 WF paper (`RESEARCH.md`).
- In the demo, the **operator** picks which attacker model the observer runs (baseline vs defense-aware) to illustrate the story. A real attacker could infer the mode from the traffic itself.
- **Mode switching is not hidden** (P7, ADR-016). The switch travels as CONTROL frames inside TLS, so the observer sees two more bucket-sized packets, and Mode 1 traffic is recognisable by its bucket sizes. We don't claim the mode is secret, only that the page is harder to name. The observer is never told the mode; the operator chooses its model.
- **Mode 2 set-level leakage.** A site in the defense's book is morphed toward one of its own anonymity set's templates (ADR-007: the client picks the set from the destination it connects to, which never goes on the wire). So the *anonymity set* a site belongs to leaks by design. We therefore claim only that within a set of K sites the attacker should do about 1/K, and we **measure and report set-level identification accuracy** honestly (Exp 3).
  - Within a set, what can still leak is *forced* cells (real bytes that would otherwise exceed the delay budget; they mirror the site's own excess traffic) and the regularized tail. Both are counted in every result.
  - Sites outside the book start on one global schedule and are routed by the radix trie after a fixed time. An observer can therefore tell a load to a book site from one to any other site. The book is public (Kerckhoffs), so this reveals "one of the book's sites" in the open world. Exp 3 is closed world, so this leak isn't measured there.
  - P8's numbers are **SIMULATED** (`results/exp3_sim/`); P9 measures the chosen points LIVE (`results/exp3/`).
  - **Measured LIVE (P9, `results/exp3/metrics.json`):** at the primary point the retrained attacker names the right set every time (set-level 1.0000) and the right site 0.5556 of the time within a set of 3 (chance 0.3333). The excess over the template (forced cells, the tail, cap hits) is what still separates sites inside a set, so the honest claim is "a set of K is leaked, and within it the attacker does better than 1/K where a site's traffic outgrows its template".
  - **Live (P9, ADR-017):** every Mode 2 packet is 1448 B, so lengths carry nothing; counts and times carry the template. The template id and the host → set table stay on the operator side: the client and exit control APIs, the collector's index and the dashboard's operator line. The observer never talks to the tunnel ends, and the console never forwards them to it (`tests/threat_model/test_console_label_free.py`, `tests/unit/test_console_stream.py`). Hostnames still travel only inside TLS (OPEN), never in CONTROL.

## 8. Out of scope (stated limitations)
- Active attackers (injecting, dropping or delaying packets), endpoint compromise, malicious exits.
- Global adversaries correlating both sides of the exit, and attacks on the exit↔website link.
- Multi-tab or background browsing (single-tab only; multi-tab is stretch S3).
- Open-world beyond our ~20 unmonitored sites. Results are tied to our network, browser build and site versions (drift: brief §6.5–6.6).
- Browser fingerprinting, cookies and other application-layer tracking.

## 9. Ethics & safety (brief §15)
- We capture **only our own traffic**, in our own tunnel, inside our own containers. Nothing on the home or expo network is ever sniffed. The capture process physically listens on our private Docker bridge only.
- We store only `(t, direction, length)`, with no payloads. Chromium net-logs used for leak checks contain hostnames, so they stay local, are gitignored, and are deleted after the check.
- We browse public landing pages only, with no logins, at modest automated rates.
- The project is framed as privacy awareness and defense evaluation, with the defense as the headline.
