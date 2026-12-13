# CipherPeek — Demo Runbook

> **Status: DRAFT.** Written from the brief (§2, §9, §10) during planning. Phases 6, 7 and 9 add the real UI steps; Phase 11 finalizes it after a cold-start dry run.
> Every Q&A answer below must be **re-checked against what was actually built** before the expo (checkboxes in §6).

## 1. Before the demo (night before)
- [ ] Laptop fully charged, charger packed. Docker Desktop set to start at login.
- [ ] `git pull`; models and datasets present (or restored from releases, `DATASET.md` §9).
- [ ] `make preflight` → all PASS.
- [ ] Replay playlists present for all three acts.
- [ ] Backup video on the Desktop and on a USB stick.
- [ ] Phone hotspot tested as a backup uplink.

## 2. At the venue (15 minutes before)
1. Connect to the venue Wi-Fi, or the phone hotspot if the Wi-Fi blocks or throttles.
2. `make up` → `make preflight`.
3. *(If venue access was granted earlier)* use the calibration model trained via `make calibrate ENV=venue` (Phase 11).
4. Open the dashboard at `http://127.0.0.1:8080` in a normal browser window, full screen on the projector.
5. Set **Mode 0** and **Attacker: baseline**, and do one warm-up visit.

## 3. The 3-minute script
| Time | Act | Operator does | Say (short) |
|---|---|---|---|
| 0:00 | Intro | Point at the "What the observer sees" panel | "An eavesdropper on an encrypted VPN-like tunnel sees only *when*, *which way*, and *how big* each packet is. No DNS, no SNI, no IPs, no content." |
| 0:20 | **Act 1** | Judge picks a site in the site picker → the fresh browser opens it | "Watch the encrypted waveform… and the observer names the site, with confidence." |
| 1:00 | **Act 2a** | Switch **Mode 1** (naive padding), judge picks a site | "We pad every packet to fixed sizes and add random dummies. The original attacker is confused." |
| 1:25 | **Act 2b** | Switch **Attacker → defense-aware**, judge picks again | "But an attacker who retrains on padded traffic gets it back. Volume and burst structure still leak." |
| 1:55 | **Act 3** | Switch **Mode 2** (morphing) with the defense-aware attacker, judge picks a site | "Now sites in a group are reshaped toward the same shared templates. Even the retrained attacker is near chance inside the group. These gauges show the bandwidth and time we pay for it." |
| 2:35 | Close | Open the results view (Pareto + confusion matrices) | "Every number here comes from our own measurements. Here's the privacy-vs-overhead trade-off." |

Wait for each prediction (final badge) before switching modes. Mode switches apply live, so there's no restart.

## 4. Fallback ladder
| Rung | When | Do |
|---|---|---|
| A. Live (venue Wi-Fi) | normal | as above |
| A′. Live (phone hotspot) | venue Wi-Fi blocks/throttles | switch the Mac's Wi-Fi to the hotspot; `make preflight` |
| B. Replay (Docker) | no usable internet | dashboard → Source: **Replay** → choose the act playlist (the **REPLAY** banner shows). Until P6: `curl -s -XPOST 127.0.0.1:7002/source -H 'content-type: application/json' -d '{"kind":"replay","playlist":"<act>"}'` |
| C. Replay (host only) | Docker broken | `make down` (if anything is half up), then `uv run cipherpeek observer serve --source replay --playlist data/playlists/<act>.json [--loop]` + `uv run cipherpeek console serve` (P6). Playlists come from `uv run cipherpeek demo playlist <act> --env home-wifi --sites …` |
| D. Video | laptop/projector failure | play the backup video |

Always say it out loud when you're in replay: "This is a recorded session replayed through the same pipeline."

## 5. Troubleshooting (to be filled from dry runs in Phase 11)
| Symptom | Fix |
|---|---|
| No predictions appear | Check the health bar; `make preflight`; is the observer capturing? |
| Page doesn't load in demo browser | `curl --socks5-hostname 127.0.0.1:1080 https://example.com`; check the exit's internet |
| Gauges show "—" | Expected until a page load completes in that mode |

## 6. Judge Q&A (from brief §10; ☐ = re-verify against the build in Phase 11)
- ☐ **"Doesn't DNS or SNI already reveal the site?"** On plain HTTPS, yes. Our threat model is an encrypted tunnel (VPN, corporate proxy, or DoH + ECH), where DNS, SNI and destination IPs are hidden. Our observer is locked to the tunnel link and structurally can't read hostnames. Our tests prove it.
- ☐ **"Why didn't simple padding work?"** Bucket padding and random chaff keep a one-to-one link between a page and its total volume, burst structure and timing envelope. An attacker who retrains on padded traces learns that link again (Exp 2).
- ☐ **"How does morphing work mid-flow?"** Following Chameleon, we index real traffic templates in a radix trie over packet-direction prefixes. As the first packets go out, the trie narrows the candidates, and the flow is shaped toward a template shared by several sites, adding only padding and delay.
- ☐ **"Is the overhead practical?"** Constant-rate defenses can multiply bandwidth several times. Morphing toward realistic shared templates is cheaper, and we show the *measured* Pareto curve so an operator can choose the trade-off.
- ☐ **"What are the limits?"** A closed world of 12 sites (plus ~20 unmonitored for open-world), single-tab browsing, set-level leakage in Mode 2, and results tied to our network and browser setup.
- ☐ **"Why does this matter to Barracuda?"** Enterprise traffic is mostly TLS 1.3 and QUIC, including sensitive AI/LLM sessions. Understanding metadata side channels helps defenders protect confidential workflows from on-path surveillance, and reason about what encrypted-traffic analytics can and can't see.
- ☐ **"Did you capture anyone else's traffic?"** No. Capture happens only inside our own private container network, on our own tunnel.

## 7. Backup video
Record after Phase 11's dry run (steps in `SETUP.md` §3E). Follow §3 exactly, and show the REPLAY banner once to demonstrate honesty.
