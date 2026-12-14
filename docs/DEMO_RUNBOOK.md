# CipherPeek — Demo Runbook

> **Status: final (Phase 11).** Every step below was run on the built system. Act 1 was rehearsed in P6 (`results/phase6/act1_rehearsal.json`), Act 2 in P7 (`results/phase7/act2_rehearsal.json`) and all three acts in P9 (`results/phase9/act3_rehearsal.json`). The kiosk act buttons, the preflight and the fallback ladder are from P11 (offline test: `scripts/ladder_offline.sh`). The cold-start dry run is logged in `PROGRESS.md` (P11 session log).
> Numbers on screen and in answers come from `results/` (cite the file). `docs/RESULTS.md` is the generated summary.

## 1. The night before (with internet)
1. Charger packed; laptop at 100 %.
2. Docker Desktop → Settings → General → **Start Docker Desktop when you sign in** is ticked (`docs/SETUP.md` §3A step 6).
3. In the project folder:
   ```bash
   git pull
   make up            # builds the image with today's code + configs (needs internet: the build asks Docker Hub)
   make web           # dashboard
   make playlists     # act1/act2/act3 replay playlists
   make console       # keep this terminal open
   make preflight     # second terminal: every line PASS (~1 min, opens 3 browser windows)
   ```
4. Backup video on the Desktop **and** on a USB stick (§7).
5. Phone: hotspot works, with enough mobile data for the day. Mode 2 picks are the heavy ones: bytes per visit and mode are in `results/calibration/calib-rehearsal.json` → `collection.by_mode` (`mb_through_tunnel` / `attempts`).

## 2. At the venue (15 minutes before)
1. **Uplink: connect the Mac to the phone hotspot.** The training data was collected over this same hotspot (DATASET §7), so it is the closest match to training conditions. Use the venue Wi-Fi only if the hotspot has no signal.
2. Start the stack and the console (Docker Desktop starts by itself at login):
   ```bash
   make up            # or `make up-offline` if there's no internet at all (then go to rung B, §4)
   make console       # keep open
   make preflight     # second terminal: all PASS → you are live (rung A/A′)
   ```
3. **Screen layout** (both supported):
   - **Projector / external screen:** System Settings → Displays → use the projector as an **extended** display. Open `http://127.0.0.1:8080` in Safari or Chrome, drag the window to the projector, full screen (⌃⌘F). The judge's demo browser opens on the **laptop** screen and closes itself after each load.
   - **Laptop only:** open the dashboard full screen on the laptop. The demo browser window appears on top for a few seconds per pick and closes itself; the waveform and verdict keep updating underneath. Say "that window is the user's browser; watch the observer's view behind it".
4. Check the health bar: every dot green (console, tunnel client, exit, observer, capture, models, browser) and the source chip says **LIVE**.
5. Click **Act 1** (top row) and do one warm-up pick yourself (the first visit starts the browser session, so it is a few seconds slower). Then click **Reset for the next judge**.
6. If the preflight's verdicts look wrong (the venue network differs), see §5 "Wrong guesses at the venue".

## 3. The 5-minute script
The **Act** row sets the tunnel mode and the attacker in one click (`configs/demo.yaml`). Wait for the **FINAL** badge before the next click. In the rehearsals the final came 7.35–13.39 s after a pick in Mode 0, 5.58–9.02 s in Mode 1 and 17.52–21.27 s in Mode 2 (`results/phase6/act1_rehearsal.json`, `results/phase7/act2_rehearsal.json`, `results/phase9/act3_rehearsal.json`).

| Time | Act (button) | Operator / judge | Say (short) |
|---|---|---|---|
| 0:00 | Intro | Point at **What the observer sees** | "An eavesdropper on an encrypted VPN-like tunnel sees only *when*, *which way* and *how big* each packet is. No DNS, no SNI, no IPs, no content: our tests enforce that." |
| 0:25 | **Act 1** · No defense | Judge picks a site in **Pick a site** | "Watch the encrypted waveform… the observer names the site, with its confidence and runners-up." Point at the ✓ against **Ground truth** (operator side, never sent to the observer). |
| 1:05 | Act 1 (optional) | Judge picks a background site ("Not in the training set") | "A site it was never trained on comes back UNKNOWN." Background sites that look like a monitored one can be false alarms (Exp 4). |
| 1:30 | **Act 2a** · Padding vs the original attacker | Judge picks again | "Now every packet is one of three sizes, plus random dummies. The attacker trained on normal traffic is lost." |
| 2:00 | **Act 2b** · Padding vs a retrained attacker | Judge picks the same site | "An attacker who retrains on padded traffic gets it back: volume and burst structure still leak." (Exp 2: `results/exp2/metrics.json`) |
| 2:35 | **Act 3b** · Morphing vs a retrained attacker | Judge picks **python** (or codeberg, arxiv, archlinux, wikipedia); wait ~20 s | "Now look-alike sites share traffic templates: every packet is 1448 B on a 50 ms beat. The retrained attacker still finds the group of three, but inside it, it's far less sure." Quote within-set vs chance from Exp 3 LIVE (`results/exp3/metrics.json` → `points/K3-P2-D500-q1`). |
| 3:25 | Gauges | Point at **Bandwidth overhead** and **Time overhead** | "This is what privacy costs: several times the bytes, and every load lasts at least its template." Fair time overhead: `results/exp3/overhead_interleaved.json`. |
| 3:50 | Close | **Results** (top right) | "Every number here comes from our own measurements, labelled LIVE or SIMULATED, each with its file. Here's the privacy-vs-overhead trade-off." |
| 4:20 | Q&A buffer, then **always Reset** | **Reset for the next judge** (top row, right) | Puts the tunnel back in Mode 0 with the baseline attacker and clears the screen, so the next judge starts at Act 1. Skipped in the dry run: the next judge would have started in Mode 2. |

If there is time, **Act 3a** (morphing vs the original attacker) fits before 3b. Never switch acts while a visit runs (the buttons are greyed out until its final verdict). Click **one** Act button, then let the judge pick: every verdict comes from a pick. One mode switch sends too little traffic to be classified, but clicking through several acts in a row did once add up to a stray verdict with no ground truth in the dry run: ignore it, or Reset.

A single UNKNOWN for a monitored site can happen live: sites change and stall. In the cold-start dry run, archive.org sometimes loaded a much lighter front page than in training (or kept loading for the full 30 s), and the observer honestly said UNKNOWN. Say so ("the site changed since we trained; the early guess still had it"), then let the judge pick another site. To check a judge favourite the night before: `make preflight SITE=<id>`.

What to say about Mode 2 rests on Exp 3 LIVE, not on one pick: the set is identified by design (set-level accuracy reported), within the set the retrained attacker beats chance 1/K for sites whose traffic outgrows the template (bitbucket, github, ubuntu) and is near chance for others (python, codeberg, …). Never say "near chance inside a set" for the whole system.

## 4. Fallback ladder
Each rung was run in P11 with its preflight profile. Rungs B and C were run with the Mac's Wi-Fi off (`scripts/ladder_offline.sh`, log in `logs/`).

| Rung | When | Do | Check |
|---|---|---|---|
| **A′ Live, phone hotspot** (preferred) | normal | Mac on the hotspot; `make up`, `make console` | `make preflight` all PASS |
| **A Live, venue Wi-Fi** | hotspot has no signal | Mac on the venue Wi-Fi; same commands | `make preflight` all PASS (the `egress` line proves internet through the tunnel) |
| **B Replay in Docker** | no usable internet | `make up-offline` (starts the built image; a plain `make up` fails offline because the build asks the registry), `make console`. On the dashboard, Source → pick `act1`/`act2`/`act3` → **Replay** (the attacker follows that act: the defense-aware one for `act2`/`act3` if it is on, else the original), then the **Act** buttons switch playlist and attacker together | `make preflight PROFILE=replay` all PASS |
| **C Replay, host only** | Docker broken | `make down` (if half up), then `make replay-host ACT=act1` (terminal 1) + `make console` (terminal 2). Act buttons switch the playlist and attacker | `make preflight PROFILE=host` all PASS. Health bar: tunnel client + exit "unreachable" (expected) |
| **D Video** | laptop or projector failure | Play the backup video (§7) | — |

In replay, the act buttons play that act's recorded traces (the interleaved overhead session, never trained on) against the act's attacker. The magenta **REPLAY** banner and frame stay on; the ground truth reads "Replayed trace was …". **Always say it:** "This is a recorded session replayed through the same observer pipeline." Replay is deterministic, so the verdicts repeat every time. In the dry run Act 2a's replay lost all three traces, and Act 2b's got github and wikipedia back while python stayed UNKNOWN: "the retrained attacker isn't perfect either". **Back to live** (or **Reset**) returns to live capture when Docker is up.

## 5. Troubleshooting
| Symptom | Fix |
|---|---|
| `make preflight` FAIL `docker` | Open Docker Desktop, wait for "Engine running", re-run |
| FAIL `compose` (a service not healthy) | `make up`; still failing: `make logs`, then `make rebuild` |
| FAIL `egress` | No internet through the tunnel: check the uplink (hotspot / Wi-Fi), `curl -s --socks5-hostname 127.0.0.1:1080 https://example.com`. No internet at all → rung B |
| FAIL `models` "runs other model ids" | `configs/live.yaml` changed since the image was built: `make up` (rebuilds) |
| FAIL `capture` (MTU / offloads / iface) | `make down && make up` (the entrypoint turns offloads off; the observer must start after the client) |
| FAIL `console` | `make console` isn't running (or `make web` was never run) |
| FAIL `load mN` "no final verdict" | The page didn't load or wasn't cut: try `make preflight SITE=wikipedia`; check the uplink |
| `make up` fails without internet (the build can't reach Docker Hub) | `make up-offline`: starts the image built the night before |
| No predictions appear | Health bar; is the observer capturing (`curl -s 127.0.0.1:7002/status`)? |
| Act / site buttons greyed out | A visit is running (wait for FINAL), the source is Replay (site picks need Live), or the observer is disconnected |
| "Reading a page load…" never ends | The segment is still open (a site with a long tail): wait up to ~30 s (the segmenter cap). The tunnel must be quiet for 2.5 s before a load is cut |
| Mode 2 pick takes ~20 s | Expected: a Mode 2 load lasts as long as its template, then 2.5 s of quiet (P9). ubuntu is the slowest site (server stalls): avoid it in Act 3 |
| A visit fails ("Visit failed: …") | The browser session is rebuilt on the next click. Check the exit's internet (`egress` line of the preflight) |
| Gauges show "—" | Expected until a judge visit completes in that mode, and after Reset |
| Wrong guesses at the venue | The models were trained on the hotspot, and on a held-out round collected over it a day later the home models still held up (`results/calibration/calib-rehearsal.json`, RESULTS.md "Calibration rehearsal"). So first switch the Mac to the hotspot (§2). Still wrong: `make models-no-timing` (timing-free models, no venue data needed) then `make up`; revert later with `git checkout configs/live.yaml && make up`. A full `make calibrate ENV=venue` is not a demo-day option: the rehearsal measured its collection time and data per mode in the same file. With about half an hour to spare, set `collect.modes: [m0]` in `configs/calibration.yaml` first (Mode 0 only), then follow the printed recommendation |
| Health bar: a component "unreachable" | Its API is down: `make ps`, `make logs`; `make up` restarts the stack. The dashboard reconnects by itself |

## 6. Judge Q&A (re-checked against the build in P11)
- ✅ **"Doesn't DNS or SNI already reveal the site?"** On plain HTTPS, yes. Our threat model is an encrypted tunnel (a VPN, a corporate proxy, or DoH + ECH), where DNS, SNI and destination IPs are hidden. The DNS lookup happens at the tunnel exit. Our observer is locked to the tunnel link and structurally can't read hostnames: it keeps three numbers per packet, and `tests/threat_model/` fails if a hostname, IP, port or payload reaches a trace, feature, model, log or its WebSocket.
- ✅ **"Why didn't simple padding work?"** Bucket padding and random dummies keep a one-to-one link between a page and its total volume, burst structure and timing envelope. An attacker who retrains on padded traces learns that link again (Exp 2, `results/exp2/metrics.json`; the feature-group shift is in `importance_shift.png`).
- ✅ *(edited in P11)* **"How does morphing work mid-flow?"** Following Chameleon, sites are grouped into anonymity sets that share real traffic templates. For the sites in our template book, the user's own tunnel client knows the destination, so it picks a random template of that site's set and tells the exit over the encrypted tunnel. Both ends then send fixed-size cells on that template's schedule from the first packet, adding only padding and delay (a 500 ms delay budget; measured holds overshoot it by about 10 ms, `PROGRESS.md` Known issues). For other sites, a radix trie over packet-direction prefixes (the Chameleon idea) picks a template after the first half second. On our traces the trie alone routed poorly, which is why book sites are routed by destination (ADR-007).
- ✅ *(edited in P11)* **"Is the overhead practical?"** It's the trade-off we measured. Mode 2 costs several times the bytes and makes every load last at least its template (`results/exp3/`). The time overhead comes from one session that interleaves the modes, so drift doesn't inflate it. The Pareto plot (simulated sweep + live points) shows cheaper points, which leak more. Chameleon and other cluster-based defenses report their own overheads; attribute those to them.
- ✅ *(edited in P11)* **"What are the limits?"** A closed world of 12 monitored sites in four look-alike groups, plus 20 background sites. Single-tab browsing. One network and one browser build. Mode 2 leaks the set by design, and live it leaks more inside a set than our simulator predicted: sites whose traffic outgrows the template are still recognisable. Saying this openly is part of the result.
- ✅ **"Why does this matter to Barracuda?"** Most enterprise traffic is now encrypted (TLS 1.3, QUIC), including sensitive AI/LLM sessions. Metadata side channels show what an on-path observer can still learn, and what encrypted-traffic analytics can and can't see. (The LLM version of this is a published attack, Whisper Leak: cite it, don't claim it.)
- ✅ **"Did you capture anyone else's traffic?"** No. Capture runs only inside our own containers, on our own tunnel. We visit public landing pages at modest rates and store only `(time, direction, length)`.
- ✅ *(new)* **"Is that live?"** Live unless the magenta REPLAY banner is on. Replay plays recorded traces through the same observer pipeline, and we say so.
- ✅ *(new)* **"What if the network here is different?"** The models were trained over this phone hotspot, which is why we use it. For another network we have a timing-free model and a calibration workflow (a small collection on the new network plus a retrain, evaluated on a held-out round: `results/calibration/`).
- ✅ *(new)* **"How fast is the guess?"** An early guess comes while the page loads, from its first 50 packets. The final one comes once the page has been quiet for 2.5 s. Inference itself is measured in `results/perf/live_latency.json`.

## 7. Backup video
Record after the cold-start dry run (`docs/SETUP.md` §3E): press ⌘⇧5 → **Record Entire Screen** → Options: microphone on if you narrate → **Record**. Run §3 exactly, including one replayed act so the REPLAY banner appears once, then stop from the menu-bar button. The video lands on the Desktop; copy it to a USB stick. Keep it out of git.
