# CipherPeek — Demo Runbook

> **Status: DRAFT.** Written from the brief (§2, §9, §10) during planning. Act 1 has the real UI steps since Phase 6 (rehearsed from the dashboard: `results/phase6/act1_rehearsal.json`), Act 2 since Phase 7 (`results/phase7/act2_rehearsal.json`), Act 3 since Phase 9 (`results/phase9/act3_rehearsal.json`, the full show in one sitting); Phase 11 finalizes it after a cold-start dry run.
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
4. `make web` (once per checkout), then `uv run cipherpeek console serve`. Open `http://127.0.0.1:8080` in a normal browser window, full screen on the projector.
5. Check the health bar: every dot filled (console, tunnel client, exit, observer, capture, models, browser). The source chip says **LIVE**.
6. Set **Tunnel mode 0 · Off**, **Attacker: Baseline**, **Model: RF**, and do one warm-up visit (the first visit also runs the browser preflight, so it takes a few seconds longer).

### Act 1 on the dashboard (P6)
1. The judge clicks a site in **Pick a site** (12 monitored sites; "Not in the training set" opens a background site to show UNKNOWN). Clicks are refused while a visit runs or while replaying.
2. The status line under the picker walks through *Waiting for a quiet tunnel → Loading in a fresh browser → Loaded in x s → Done*. A headed Chromium opens on the Mac's screen and closes on its own once the observer has cut the load.
3. On the waveform the load appears as amber (outgoing, above) and azure (incoming, below) bars in a shaded band. A dashed **early** pin appears first, then the solid **final** pin with ✓/✗ against the judge's pick.
4. **The observer's guess** shows the site name, the top-3 bars against the threshold τ (red tick), and **EARLY · provisional** turning into **FINAL**. Point at **What the observer sees**: the same packets as three numbers, with DNS / SNI / IP / URL / payload struck out.
5. **Ground truth** (grey chip) is the operator's knowledge, never sent to the observer. Say so if asked.
6. BO shows 0.0 % in Mode 0 (no shaping by construction). TO compares this load with the site's median during collection, and in Mode 0 its caption says it is only site/network variation.
7. Wait for the final verdict before the next pick. In the rehearsal it came 7.35–13.39 s after the click.

### Act 2 on the dashboard (P7)
Nothing is restarted: the browser, tunnel, observer and console keep running throughout.
1. **2a.** With **Attacker: Baseline** still selected, click **Tunnel mode → 1 · Padding**. The label reads "exit syncing…" for a moment, until the exit has acknowledged. From now on every packet is one of three sizes, and random dummy packets fill the load while data flows.
2. The judge picks a site, exactly as in Act 1. On the waveform, bars now come in three fixed heights. The verdict panel shows what the **Mode 0-trained** attacker makes of padded traffic (its model line reads `baseline attacker (m0)`).
3. Point at the gauges:
   - **BO** is the padding and dummy bytes over real data for this load (client counters).
   - **TO** compares the load time with the site's Mode 0 median; its caption says it includes site/network variation.
   - **Shaping delay** reads 0 ms: Mode 1 never holds a packet back.
4. **2b.** Click **Attacker → Defense-aware**. It enables itself once a model trained on this exact Mode 1 configuration (`m1-<config_id>`) is loaded. The judge picks again, ideally the same site.
5. After a visit, the demo browser's own traffic after the page load can show up as an extra segment: a site's late requests (github does this), then the browser closing. On the waveform it is labelled **"after load"**. It never replaces the page's verdict (ADR-016). If a judge asks, it is a classification of the leftover traffic, not of a page.
6. Switching back to **0 · Off** with the defense-aware attacker selected moves the observer back to the baseline model, because in Mode 0 the baseline *is* the attacker trained on that traffic.
7. **Rehearsed** (`results/phase7/act2_rehearsal.json`, screenshots `docs/screenshots/p7-act2*`): 2a baseline UNKNOWN on github and python; 2b defense-aware github 79 % and python 93 %, both match. The final guess came 5.58–9.02 s after the click. What to say rests on Exp 2 (`results/exp2/metrics.json`): the not-retrained attacker drops (RF 0.5278, XGB 0.1583 top-1); the retrained one recovers (RF 0.9889, XGB 0.9750); and in its models the cumulative-volume features carry more of the signal than in Mode 0 (`importance_shift.png`).

### Act 3 on the dashboard (P9)
Nothing is restarted. Act 3 follows Act 2 directly.
1. **3a.** Select **Attacker → Baseline**, then click **Tunnel mode → 2 · Morphing**. The primary operating point (K3-P2-D500-q1, tag `m2-794bb4c0`) switches on at both ends. A line under the controls, marked **Mode 2 · operator only**, shows the point and, once a page loads, the template it plays (e.g. `s2p0`), how it was chosen (`destination`), the cells sent by each end and the longest hold. Only the operator sees this line: the observer panel never gets it.
2. The judge picks a site. In Mode 2 **every packet is 1448 B**, so the waveform shows equal bars on a 50 ms beat. The load lasts as long as its template, not as long as the page: up to ~26 s for bitbucket, debian and github. **Wait for FINAL**: it comes after the template ends plus the 2.5 s quiet gap.
3. **3b.** Click **Attacker → Defense-aware**. It enables itself once a model trained on this exact Mode 2 point is loaded (`m2-794bb4c0`). The judge picks again. The retrained attacker's guess lands in the right set of three (set-level leaks by design); which of the three it names is much less certain. Say only what Exp 3 LIVE measured (`results/exp3/metrics.json` → `points/K3-P2-D500-q1`): set-level 1.0000; within-set 0.5556 vs chance 0.3333; near chance for sites like python or codeberg, high for sites whose traffic outgrows the template (bitbucket, github, ubuntu). **Pick python, codeberg, arxiv, archlinux or wikipedia** to show the confusion inside a set.
4. Point at the gauges:
   - **BO** is large in Mode 2: every load is padded up to its template.
   - **TO** compares the load time with the Mode 0 median, and the caption now shows the **mean shaping hold per frame**. Mode 2 holds data for at most 500 ms.
   - The fair TO comes from the interleaved session (`results/exp3/overhead_interleaved.json`).
5. Switching back to **0 · Off** with the defense-aware attacker selected moves the observer back to the baseline model, as in Act 2.
6. **Rehearsed** (`results/phase9/act3_rehearsal.json`, LIVE, git `e6237d4`, Acts 1 → 2 → 3 in one sitting from the dashboard, nothing restarted, 0 browser console errors; screenshots `docs/screenshots/p9-*`). Small n, so this is rehearsal evidence, not an accuracy metric:

   | act | attacker | github | python |
   |---|---|---|---|
   | 1 (m0) | baseline | github 93 % ✓ | python 64 % ✓ |
   | 2a (m1) | baseline | UNKNOWN | UNKNOWN |
   | 2b (m1) | defense-aware | github 98 % ✓ | UNKNOWN |
   | 3a (m2) | baseline | UNKNOWN | UNKNOWN |
   | 3b (m2) | defense-aware | UNKNOWN | codeberg 40 % (python's own set: codeberg 39.7 %, arxiv 34.0 %, python 26.3 %) |

   - In Mode 2 the final came 17.52–21.27 s after the click (7.17–12.2 s in Modes 0 and 1). The gauges showed BO +584.0 % to +886.5 % and a mean hold of 28–271 ms per frame.
   - What to say rests on Exp 3 LIVE (`results/exp3/metrics.json`), not on these four visits. The retrained attacker names the right *set* every time (set-level accuracy is reported), and inside a set it does better than chance where a site's own excess traffic shows (forced cells, the tail after the template, cap hits; per-site numbers in the file). Quote the file's numbers, never this table.

## 3. The 3-minute script
| Time | Act | Operator does | Say (short) |
|---|---|---|---|
| 0:00 | Intro | Point at the "What the observer sees" panel | "An eavesdropper on an encrypted VPN-like tunnel sees only *when*, *which way*, and *how big* each packet is. No DNS, no SNI, no IPs, no content." |
| 0:20 | **Act 1** | Judge clicks a site in **Pick a site** → a fresh browser opens it; wait for the **FINAL** badge (steps above) | "Watch the encrypted waveform… and the observer names the site, with confidence." |
| 1:00 | **Act 2a** | Switch **Mode 1** (naive padding), judge picks a site | "We pad every packet to fixed sizes and add random dummies. The original attacker is confused." |
| 1:25 | **Act 2b** | Switch **Attacker → defense-aware**, judge picks again | "But an attacker who retrains on padded traffic gets it back. Volume and burst structure still leak." (measured: Exp 2, `results/exp2/metrics.json`) |
| 1:55 | **Act 3** | Switch **Mode 2** (morphing) with the defense-aware attacker, judge picks a site (python is a good pick) | "Now sites in a group of three are reshaped into the same shared templates. The retrained attacker still finds the group, but inside it, it's right about half the time where chance is a third, and it does worst on sites that fit their template. These gauges show what we pay: several times the bytes and slower page loads." (Exp 3 LIVE: `results/exp3/metrics.json`) |
| 2:35 | Close | Click **Results** (top right): every value shows the file it came from | "Every number here comes from our own measurements. Here's the privacy-vs-overhead trade-off." |

Wait for each prediction (final badge) before switching modes. Mode switches apply live, so there's no restart.

## 4. Fallback ladder
| Rung | When | Do |
|---|---|---|
| A. Live (venue Wi-Fi) | normal | as above |
| A′. Live (phone hotspot) | venue Wi-Fi blocks/throttles | switch the Mac's Wi-Fi to the hotspot; `make preflight` |
| B. Replay (Docker) | no usable internet | dashboard control strip → Source: pick the act's playlist and speed → **Replay**. The magenta **REPLAY** banner and frame show, and the ground truth line reads "Replayed trace was …". **Back to live** returns. (CLI equivalent: `curl -s -XPOST 127.0.0.1:7002/source -H 'content-type: application/json' -d '{"kind":"replay","playlist":"<act>"}'`) |
| C. Replay (host only) | Docker broken | `make down` (if anything is half up), then `uv run cipherpeek observer serve --source replay --playlist data/playlists/<act>.json [--loop]` + `uv run cipherpeek console serve`. The health bar then shows tunnel client and exit as unreachable (expected); the REPLAY banner shows. Playlists come from `uv run cipherpeek demo playlist <act> --env home-wifi --sites …` |
| D. Video | laptop/projector failure | play the backup video |

Always say it out loud when you're in replay: "This is a recorded session replayed through the same pipeline."

## 5. Troubleshooting (to be filled from dry runs in Phase 11)
| Symptom | Fix |
|---|---|
| No predictions appear | Check the health bar; `make preflight`; is the observer capturing? |
| Page doesn't load in demo browser | `curl --socks5-hostname 127.0.0.1:1080 https://example.com`; check the exit's internet |
| Gauges show "—" | Expected until a page load completes in that mode |
| Health bar: a component shows "unreachable" | That component's API is down: `make ps`, `make logs`; `make up` restarts the stack. The dashboard reconnects on its own |
| Site buttons are greyed out | A visit is running, the source is Replay ("Switch the source to Live…"), or the observer is disconnected |
| "Reading a page load…" never ends | The segment is still open (a site with a long tail): wait up to ~30 s (the segmenter's cap). The tunnel must be quiet for 2.5 s before a load is cut |
| A visit fails ("Visit failed: …") | The browser session is rebuilt on the next click. Check the exit's internet: `curl --socks5-hostname 127.0.0.1:1080 https://example.com` |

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
