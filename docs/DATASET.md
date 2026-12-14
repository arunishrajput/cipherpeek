# CipherPeek — Dataset & Collection Protocol

> Implements brief §5.3, §6.2–6.3, §6.6 and §15. Phase 3 finalizes this file with the flags, sites and dates actually used.

## 1. What a trace is
One page load, as seen by the observer on the tunnel link: a sequence of `(t, direction, length)` rows cut by the shared segmenter (`ARCHITECTURE.md` §9). The trace is stored as one Parquet file with exactly those three columns (§7). Labels and metadata live separately in the index.

## 2. Visit lifecycle (one slot) — final (P3, `cipherpeek.collector.visit`)
1. Wait until the observer reports the tunnel idle ≥ `idle_gap_s` + `idle_margin_s` (`GET /idle`). `/idle` counts only packets already parsed, so a second reading `idle_confirm_s` later must confirm the silence (ARCHITECTURE §10). `idle_gap_s` (2.5 s, ADR-004) is read from the observer's `/status` at session start, never copied.
2. Snapshot the counters: tunnel mode, reconnect count and real/wire bytes (client `/status`), capture queue drops (observer `/status`).
3. Arm recording: `POST /record/arm {trace_id, rel_path, timeout_s = record_start_timeout_s}`. The trace id is a random UUID; the path (`traces/<env>/<mode_tag>/<round_id>/<trace_id>.parquet`) contains no site name. The observer records the next kept segment that starts after arming.
4. Launch a **fresh** Chromium (new temp profile) through SOCKS5 with the shared launcher (§3).
5. Navigate to the site URL (`nav_timeout_s`) and wait for the `load` event.
6. Read page metadata: HTTP status, whether the final host matches, `page_load_ms` (Navigation Timing), and captcha/consent heuristics (booleans).
7. **Dwell adaptively** until the observer reports the recording finished (the segmenter's idle gap after the page's last packet, or a cap), at least `dwell_min_s` after `load` and at most `dwell_max_s` after navigation (> `max_trace_s` + `idle_gap_s`). So the browser-close burst never joins a trace, whatever the site's tail (ADR-012). After a navigation error the browser closes at once.
8. Close the browser and delete the profile.
9. Fetch the recording result (`GET /record/{trace_id}`, up to `record_finish_timeout_s`) and snapshot the counters again.
10. Judge the visit (§5). An OK trace stays where the observer wrote it; a rejected one moves to `data/quarantine/…`.
11. Append the index line: `status: ok`, or `quarantined` with a reason (§7).

Stack problems (tunnel down, observer not capturing or not idle, API errors) raise `InfraError`: the attempt is not counted, the runner waits up to `infra_wait_max_s` for the stack to be healthy again, and otherwise stops so the run can be resumed.

## 3. Browser configuration (FR-C1, FR-C2) — final (P3, `cipherpeek.collector.browser`, `configs/collector.yaml`)
Verified on Chromium 160.0.8195.19 (Playwright 1.66) by the launcher preflight and the leak check (§6).
- **Binary:** Playwright-bundled Chromium, the **same binary and mode for collection and demo** (ADR-011). `channel="chromium"` (full Chromium, new headless mode), not the separate headless shell. The version is recorded per trace.
- **One launcher.** `cipherpeek.collector.browser.Launcher` is the only code that starts Chromium; the demo launcher (P5/P6) uses it with `headless=False`.
- **State:** a fresh `user_data_dir` per visit (no cache, cookies, history or service workers), deleted on close; `service_workers="block"`; viewport 1366×768 at device scale factor 1, locale `en-US`, timezone `Asia/Kolkata`.
- **User agent:** new headless mode sends `HeadlessChrome/<v>`; headed sends `Chrome/<v>`, and the client hints (`sec-ch-ua*`) are identical in both. The launcher sends the headed UA in **both** modes, derived from the native one by the preflight, so sites serve collection and the demo the same page (ADR-012).
- **Proxy & DNS:** `--proxy-server=socks5://127.0.0.1:1080` and `--host-resolver-rules="MAP * ~NOTFOUND , EXCLUDE 127.0.0.1"`, so all DNS is remote (at the exit) and the host never resolves site names.
- **Flags** (Playwright also passes its own defaults, which already include several of these):

| Flag | Why |
|---|---|
| `--disable-quic` | No HTTP/3; QUIC can't go through SOCKS anyway (brief §6.3) |
| `--disable-background-networking` | Stops background requests (variations, etc.) |
| `--disable-component-update` | No component updater traffic |
| `--disable-sync`, `--no-first-run`, `--no-default-browser-check` | No sync, sign-in or first-run pages |
| `--disable-domain-reliability`, `--no-pings`, `--metrics-recording-only`, `--disable-breakpad` | No telemetry or reporting |
| `--disable-client-side-phishing-detection` | Safe Browsing client-side model off |
| `--dns-prefetch-disable` | No DNS prefetch |
| `--disable-default-apps`, `--disable-extensions`, `--mute-audio` | No extensions or default apps |

- **One merged `--disable-features`.** Chromium honours only the **last** copy of the switch, and Playwright passes its own first. Passing a second list silently re-enabled Playwright's (P3 test: `HttpsUpgrades` came back and `http://` navigations were upgraded). So the launcher passes one list: Playwright 1.66's defaults (incl. `OptimizationHints`, `NetworkTimeServiceQuerying`, `PreconnectToSearch`, `AimEnabled`, `MediaRouter`, `HttpsUpgrades`) followed by ours (`Translate`, `AutofillServerCommunication`, `InterestFeedContentSuggestions`). The preflight reads `chrome://version` and fails if the last copy drops any feature an earlier copy lists, so a Playwright upgrade that grows its list is caught. The P2 probe still had two lists, which explains its 2–4 packets before navigation; with one list, traces start after navigation.
- **Prefs:** `<profile>/Default/Preferences`: `safebrowsing.enabled=false`, `safebrowsing.enhanced=false`, `net.network_prediction_options=2` (never: no prefetch or preconnect), verified through `chrome://prefs-internals` by the preflight. `<profile>/Local State` (browser-wide prefs): `dns_over_https.mode="off"`.
- **Why Secure DNS is off.** With the default automatic mode, Chrome upgrades to DNS-over-HTTPS when the system resolver is a known DoH provider. An idle browser then sent DoH probe queries from ~5 s after launch, repeating every few seconds, as **direct** connections (not via the proxy). They failed only because the host-resolver rule blocked resolving the resolver's name. That behaviour depends on the network's DNS settings, so it is switched off. With it off, an idle browser makes no request at all (leak check, §6). Setting the pref in `Default/Preferences` had no effect: it is a Local State pref.
- **Verification:** the preflight (flags present, feature merge intact, prefs applied, UA derived) runs at the start of every collector session; the leak check (§6) is the ground truth for network behaviour. If a background connection appears, add the corresponding flag here.

## 4. Rounds, slots and labels — final (P3, `cipherpeek.collector.plan`, `.run`)
- A **round** is one pass in which every monitored site gets `visits` slots and every unmonitored site gets `unmonitored_visits` slots. Rounds are numbered `r01…r05` and run in order. Within a round the slot order is a seeded shuffle (round *r* uses `rounds.seed + r`), so the plan depends only on the site list, the counts and the seed.
- A slot is `(round_id, site_id, k)`, `k` = the site's visit number in the round. **Resume:** the index is the state. Re-running the same `collect run` command skips slots with an OK attempt and continues the attempt count of the others.
- **Retries:** a failed attempt goes to the back of its round's queue, so retries are spread out in time, until the slot has used 1 + `max_retries` attempts. `--retry-exhausted` gives exhausted slots a fresh budget on top of their count.
- **Politeness:** at least `min_site_gap_s` between two visits to the same site; the scheduler takes the next eligible slot meanwhile.
- **Blocked sites:** a site with `site_block_after` failed attempts in a row is skipped for the rest of the run and reported (the run exits with status 2), so a site that starts blocking isn't hammered.
- Each round is tagged with `env` (network environment, e.g. `home-wifi`, `venue`) and each line with its collection time. Collecting later rounds (site drift) appends `--first-round 6 …` without disturbing old ones.
- Labels (`site_id`) come from the collector's slot plan, never from the traffic.
- The P3 pilot used the tag `pilot-m0` (mode 0), kept apart from `m0`.
- The P5 parity check (ADR-011/014) uses the tag `parity-m0` (mode 0) with `kind: parity`: 12 monitored sites × 1 visit per round, rounds alternating headed / headless in the order H L L H H L (`scripts/collect_parity.sh`, `collect run --kind parity [--headed]`). It is never trained on (training selects kinds monitored/unmonitored of one tag).

## 5. Quality & quarantine (FR-C4) — final (P3, `cipherpeek.collector.quality`)
Rules run in this order; the first failing one names the reason. Thresholds live in `configs/collector.yaml: quality`.

| Reason | Rule |
|---|---|
| `tunnel_reconnect` | the tunnel reconnected during the visit (the trace would span two connections) |
| `capture_drop` | the observer's capture queue dropped packets during the visit |
| `nav_error` | navigation timeout or `net::ERR_*` (only the code is stored) |
| `http_error` | main document status ≥ 400 |
| `captcha` | title regexes or bot-challenge selectors (boolean only) |
| `consent` | a visible consent-management container (if `quarantine_consent`) |
| `offsite_redirect` | the page ended outside the site's host (subdomains and `final_hosts` allowed) |
| `close_in_trace` | the trace was still recording when the browser closed |
| `no_segment` | no kept segment for the page itself (e.g. a page below `min_packets`, a recording timeout) |
| `noise_start` | the trace started more than `launch_tolerance_s` before the browser launch (traffic from elsewhere) |
| `late_start` | the recorder discarded a short fragment before the trace began (`skipped_short > 0`). No traffic precedes navigation, so that fragment was the page's own start: a gap ≥ `idle_gap_s` early in the load cut it off (probe: 1 of 3 w3c visits started 2.58 s after navigation) |
| `cut_before_load` | the segmenter closed the trace before the `load` event (a mid-load gap ≥ `idle_gap_s`) |
| `too_small` | `n_packets < min_packets` or `bytes_in < min_bytes_in` |
| `cap_hit` | `max_trace_s` / `max_packets` reached: kept with flag `cap_hit` by default (`cap_hit_policy: keep`, because the live pipeline cuts at the same cap), or quarantined |

Each slot gets up to `max_retries` (2) retries. Quarantine reasons are counted in the dataset report. Sites with high quarantine rates are flagged for replacement; the probe (task 3.2) applies the same rules with no retries.

- **`offline` (P9):** set by the run, not by the quality rules. When the exit could not open the page's connection (`net::ERR_SOCKS_CONNECTION_FAILED`) and this Mac can't reach the site either (a TCP connect to port 443, no request sent), the attempt is an internet outage. It is recorded (`reject_reason: offline`), but it doesn't use up the slot or count toward blocking the site, and the run waits for the internet (`configs/collector.yaml` → `outage`, not part of `collector_version`). Added after an outage on 2026-12-14 (≈13:42–15:03 IST) failed every visit of the primary Mode 2 run; those 271 earlier lines keep their original reason `nav_error`.

## 6. Leak verification (FR-C6, brief §6.3) — final (P3, `cipherpeek.collector.leakcheck`)
`cipherpeek collect leakcheck` runs the shared launcher with `--log-net-log=<tmp> --net-log-capture-mode=Default`, first on an **idle** browser (no navigation, `leakcheck.idle_s`), then for one visit per site (`load` + `leakcheck.dwell_s`). It parses each net-log and asserts:
- every TCP connect (`TCP_CONNECT_ATTEMPT`) goes to `127.0.0.1:1080` (SOCKS): no direct sockets;
- no QUIC session and no UDP datagram sent (`UDP_BYTES_SENT`). UDP `connect()` calls without datagrams (Chromium's IPv6 reachability probe, which only picks a route) are counted separately as `udp_route_probes`;
- no host DNS: no `HOST_RESOLVER_SYSTEM_TASK` / `HOST_RESOLVER_DNS_TASK`, no `DNS_TRANSACTION` or `DNS_OVER_HTTPS` source. Resolver requests for the mapped `~notfound` name fail before any query and don't count;
- the idle browser makes no request at all;
- and, as a parser sanity check, that SOCKS5 handshakes (`SOCKS5_CONNECT` events on `SOCKET` sources in Chromium 160) and proxy connects were seen.

Requests are tallied by Chromium traffic annotation, named by recomputing Chromium's annotation hash. Page-associated annotations are the page's own loads plus requests Chrome makes because the page asks for them: favicon, OpenSearch description, web app manifest, and `reporting` (Reporting API / CSP reports to endpoints the page names; seen on 2 sites in P3). Any other annotation is listed for review. Output: `results/phase3/leakcheck.json` (counts, annotation names and site labels only). The net-logs contain hostnames, so they stay in a temp dir and are deleted after parsing; `--show-hosts` prints non-page hosts to the terminal for debugging and never writes them.

## 7. Storage layout & index schema — final (P3, `cipherpeek.collector.index`)
```
data/
├── traces/<env>/<mode_tag>/<round_id>/<trace_id>.parquet   # columns: t (float64), direction (int8), length (int32)
├── quarantine/<env>/<mode_tag>/<round_id>/<trace_id>.parquet
├── index.jsonl                                             # one JSON object per slot attempt (append-only, fsynced)
├── probe/phase3/<run_id>/visits.jsonl                      # site-probe attempts (same schema), never part of a dataset
├── playlists/<name>.json                                    # replay playlists (P5): trace paths only, no labels
└── archives/                                               # packed datasets for release upload
```
**Index fields** (`IndexRecord`, strict: unknown fields are rejected):
- identity: `trace_id` (random UUID hex), `site_id`, `kind` (monitored|unmonitored|parity|overhead|calib), `mode_tag`, `mode`, `defense_config_id`, `round_id`, `slot`, `attempt`, `env`, `collected_at` (ISO, UTC, at navigation);
- verdict: `status` (ok|quarantined), `reject_reason`, `flags` (e.g. `cap_hit`);
- trace stats from the observer: `n_packets`, `bytes_out`, `bytes_in`, `duration_s`, `cap_hit`, `end_reason`, `segmenter_version`;
- page metadata: `page_load_ms`, `load_event_s` (load − navigation), `start_offset_s` (trace start − navigation), `skipped_short` (short fragments discarded before the trace; schema 2), `http_status`, `final_host_ok`, `nav_error` (a code, never a message), `captcha`, `consent`;
- provenance: `chromium_version`, `collector_version` (`1-<hash of the browser/visit/quality config>`);
- overhead inputs: `tunnel_counters` (up/down real/wire bytes over the visit window, from before arming to after the recording finished; from P7 also up/down pad/dummy), `shaping_delay_ms` (from P7: measured, client up + exit down over the same window, so 0.0 in Modes 0 and 1; null on lines written before P7), `shaping_held_frames` (P9: how many frames both shapers held back; mean hold = `shaping_delay_ms` / `shaping_held_frames`; null on older lines), `visit_s`;
- Mode 2 (P9): `mode2` = the point and each end's view of the visit's page load after it (`template`, `routed`, `cells` by kind scheduled/forced/tail, `max_delay_ms`, `load`); null outside Mode 2 and on older lines. Operator-side like every index field: it is never a feature;
- browser: `headless` (P5; true/false). Optional: lines written before P5 lack it (`null`) and were all collected headless (`configs/collector.yaml` `browser.headless: true`). Adding it changed no `data_hash` (the hash covers trace ids + file contents).

The index is written only by the collector (`cipherpeek.collector.index`); training reads it through `cipherpeek.common.index` (P4), and the observer never reads it (`THREAT_MODEL.md` §5, item 6). No URLs or hostnames are stored. Page metadata is used only for quality checks and TO, **never** as features. Trace files a recording wrote without an index line (an interrupted run) are "orphans": the report counts them, and pack and training ignore them.

## 8. Mode tags & defense config ids — final (P7 Mode 1, ADR-016; P9 Mode 2, ADR-017)
- `m0`: Mode 0. `pilot-m0` (the P3 pilot) and `parity-m0` (the P5 parity check) are Mode 0 traffic kept apart.
- `m1-<cfg>` / `m2-<cfg>`: `<cfg>` is the first 8 hex digits of the SHA-256 of the canonical JSON of `{"algo": <policy ALGO>, "params": <that mode's configs/tunnel.yaml section>}` (`cipherpeek.tunnel.policies.config_id`). The algorithm version makes traffic shaped by different code get a different tag. The collector writes `{"mode", "config_id", "algo", "params"}` to `data/defense_configs/<cfg>.json` (included in the pack). `pilot-m1-<cfg>` keeps a pilot apart.
- **P7 Mode 1:** `m1-62992b9a` = `ALGO` 1, buckets 512 / 1024 / 1426 B, 20 PAD frames/s per direction while active, active window 500 ms.
- **P9 Mode 2:** one tag per operating point. `<cfg>` hashes `{"algo": 1, "params": {point, book, sets, cell, new_load_ms}}` (the book is named by its own config id, which hashes K, P, D, coverage, the design and the m0 data): **`m2-794bb4c0`** = primary K3-P2-D500-q1 (book `273e37b1`), `m2-8a00befa` = K2-P4-D500-q0.9 (book `78c3e045`), `m2-3425320e` = K6-P4-D500-q1 (book `4611ba0e`). `pilot-m2-<cfg>` keeps a pilot apart. `collect run --mode-tag m2-<cfg>` selects that point live.
- **Interleaved overhead run (P9, `collect overhead`):** `kind: overhead`, tags `overhead-<tag>` (`overhead-m0`, `overhead-m1-62992b9a`, `overhead-m2-794bb4c0`): the modes alternate within one session (every site × visit × mode shuffled per round), for a fair TO (EXPERIMENTS §3.4). Never a training selection.
- `collect run --mode-tag <tag>` puts the tunnel into the tag's mode itself and refuses a tag whose id the running tunnel doesn't have (ARCHITECTURE §11).

## 9. Backup & restore — final (P3, `cipherpeek.collector.pack`)
- **Pack:** `uv run cipherpeek data pack --mode-tag m0 --env home-wifi` → `data/archives/cipherpeek-data-<tag>-<env>-<YYYYMMDD>.tar.zst` + `<archive>.sha256` (`shasum -a 256 -c` format). The archive holds exactly the trace files the selected index lines reference (OK under `traces/`, rejected under `quarantine/`), those lines as `index-<tag>-<env>.jsonl`, any defense configs, and `MANIFEST.json`. It is a standard `.tar.zst` (zstd via pyarrow): `tar -tf` lists it.
- **Upload:** `gh release create data-<tag>-<env>-<YYYYMMDD> <archive> <archive>.sha256 --title "…" --notes "<counts summary>"` (private repo).
- **Restore:**
  1. `gh release download data-<tag>-<env>-<YYYYMMDD> -D data/archives`
  2. `uv run cipherpeek data unpack data/archives/cipherpeek-data-<tag>-<env>-<YYYYMMDD>.tar.zst` (add `--data-dir <dir>` to restore elsewhere). It verifies the sha256, refuses members outside the expected areas, never overwrites a different existing file, and merges index lines without duplicates (by `trace_id`). Re-running it is a no-op.
  3. `uv run cipherpeek data report --mode-tag <tag>`: the `data_hash` must equal the one in the archived report.
- Models (`artifacts/models/`) can be packed and released the same way before the demo (`models-<date>`).

### Collected datasets
| Tag / env | Collected | Content | Release | data_hash (OK traces) |
|---|---|---|---|---|
| `m0` / `home-wifi` | 2026-12-13, 08:22–10:25 UTC (r01 08:22, r02 08:46, r03 09:10, r04 09:34, r05 09:58; two exhausted ubuntu slots of r03/r05 were retried at 10:23/10:25) | 560 OK traces (12 × 5 × 6 + 20 × 5 × 2), 587 attempts, 26 quarantined files | `data-m0-home-wifi-20261213` (3.3 MB `.tar.zst` + `.sha256`; restore tested) | `54f5a23c752d9b2e3b263af649eb5766b8b7b77730bacfe2836346e9ab05627c` |

| `m1-62992b9a` / `home-wifi` | 2026-12-13, 17:40–19:24 UTC (r01 17:40, r02 18:02, r03 18:22, r04 18:43, r05 19:04), Mode 1 (ADR-016) | 460 OK traces (12 × 5 × 6 + 20 × 5 × 1), 472 attempts (cut_before_load 8, nav_error 3, late_start 1) | `data-m1-62992b9a-home-wifi-20261213` (2.6 MB `.tar.zst` + `.sha256`, includes `defense_configs/62992b9a.json`; restore tested: same data_hash) | `2f4b377a7860bcf7696bd1d90b3873041a389835b35057a4989b4a2ccc546e06` |

| `m2-794bb4c0` / `home-wifi` | 2026-12-14, 07:09–11:57 UTC (r01 07:09–07:45; an internet outage 08:12–09:33 failed every visit of r02–r05 and blocked all sites; the rest resumed 10:03 with `--retry-exhausted`), Mode 2 primary point K3-P2-D500-q1 (ADR-017) | 460 OK traces (12 × 5 × 6 + 20 × 5 × 1), 741 attempts (nav_error 275, of which 271 the outage; cut_before_load 6); 62 OK traces flagged `cap_hit` | `data-m2-794bb4c0-home-wifi-20261214` (18.4 MB `.tar.zst` + `.sha256`; restore tested: same data_hash) | `f114f947bede621822e96fb0743715ca6ae101e5cebd4c6680b700dfec2ee50a` |

| `m2-3425320e` / `home-wifi` | 2026-12-14, 12:50–13:44 UTC, Mode 2 secondary point K6-P4-D500-q1, **reduced** (3 rounds × 4, monitored only) | 144 OK traces (12 × 3 × 4), 150 attempts (cut_before_load 5, nav_error 1); 16 OK traces flagged `cap_hit` | `data-m2-3425320e-home-wifi-20261214` (5.2 MB `.tar.zst` + `.sha256`; restore tested: same data_hash) | `34be21b89db6a27e81962b0b35c6ba324c392b3663008f27eb73e2bacec74c02` |

| `m2-8a00befa` / `home-wifi` | 2026-12-14, 12:06–12:50 UTC (+ one ubuntu slot retried 15:37 with `--retry-exhausted`), Mode 2 secondary point K2-P4-D500-q0.9, **reduced** (3 rounds × 4, monitored only) | 144 OK traces (12 × 3 × 4), 149 attempts (cut_before_load 3, nav_error 2); 0 `cap_hit` | `data-m2-8a00befa-home-wifi-20261214` (2.0 MB `.tar.zst` + `.sha256`; restore tested: same data_hash) | `490ef573a4fa277b037e239e36dd5d5c2b571f63999589e1ba8b39d2c26e0c6a` |
| `overhead-m0` / `overhead-m1-62992b9a` / `overhead-m2-794bb4c0` (`kind: overhead`) / `home-wifi` | 2026-12-14, 13:45–15:35 UTC, the interleaved session (task 9.5b): every monitored site × visit × mode shuffled per round, the tunnel switched live per visit | 322 OK of 324 slots (m0 108, m1 106, m2 108; ubuntu m1 r02#3 and r03#2 exhausted), 365 attempts (late_start 24, all m0/m1; cut_before_load 13; nav_error 6) | `data-overhead-home-wifi-20261214` (one archive per tag; the m2 archive restore-tested) | `1c7b8e0f93ea63e72e810a37247840a17a626d89ca6237d97f8f10ea58d50b79` (all three tags together, `results/exp3/overhead_interleaved.json`) |

| `parity-m0` (`kind: parity`) / `home-wifi` | 2026-12-13, 12:49–13:07 UTC (P5 parity check: headed demo-browser vs headless control rounds, never trained on) | 72 OK traces (12 sites × 6 rounds) + 5 quarantined, 77 index lines | `data-parity-m0-home-wifi-20261214` (0.4 MB `.tar.zst` + `.sha256`, packed and released in P10 so the clean room can rerun `eval parity`; restored by the P10 clean-room check) | `9f446d9868fceb99dae2229db14b4860400dde23e1e1bb2efeef881d16c5e000` (`results/phase5/parity_check.json`) |

Details: `results/dataset/report_m0.json`, `results/dataset/report_m1-62992b9a.json`, `results/dataset/report_m2-794bb4c0.json` + PNGs. The m1 rounds were collected about 7 h after the m0 rounds, on the same network: time overheads computed across the two mix in drift (EXPERIMENTS §3.4). Other tags in `data/` are not datasets: `pilot-m0` (the P3 pilot) and `probe-<run_id>` (site probes); `parity-m0` (the P5 parity check) is not a training dataset but is released (row above). The releases the P10 clean room restores are listed in `configs/results.yaml` → `clean_room.releases`.

## 10. Drift & re-collection (brief §6.5–6.6)
- Rounds carry dates and an `env`, so new rounds can be added without disturbing old ones. Evaluations select by env and date range.
- **The `home-wifi` env is the user's phone hotspot** (confirmed by the user in P11): every dataset above was collected with the Mac on the same phone's personal hotspot. The tag name predates that note and is kept, because model ids and data hashes depend on it. At the venue, the same hotspot is the uplink closest to training conditions (DEMO_RUNBOOK §2).
- **Venue calibration (P11, ADR-019):** `make calibrate ENV=<venue>` collects `configs/calibration.yaml` → `collect` (per demo mode: rounds × visits per monitored site + background visits) under env `<venue>` with the usual mode tags and kinds, then `cipherpeek calibrate fit` → `results/calibration/<venue>.json`. Training on home + venue selects `env="home-wifi+<venue>"` (rounds qualified by env). Calibration sets are small and are not released unless they are used for the demo.

## 11. Ethics & rate limits (brief §15)
- Only public landing pages, no login, no form submission.
- Round-robin scheduling means each site sees at most one visit per `≈ (number of sites × visit time)`. A per-site minimum gap is also enforced (`configs/collector.yaml: min_site_gap_s`).
- We store only `(t, direction, length)` and booleans/timings in the index. No page content, cookies or screenshots are stored.

## 12. Site selection criteria (used to propose `configs/sites.yaml` in P3)
1. A public landing page that needs no login and has no paywall.
2. Loads from India without a consent wall, captcha or bot block (verified by the P3 probe).
3. Reasonably stable content (avoid feeds that change every minute, autoplay video and persistent streaming connections).
4. A range of page weights (small, medium and heavy).
5. **Look-alike pairs or triples** (same category, CMS or framework, e.g. two documentation sites or two news front pages), so Mode 2 anonymity sets are realistic and the attack isn't trivially easy.
6. Recognisable to judges, because they pick from the monitored list.
7. Unmonitored sites follow the same criteria and are disjoint from the monitored list.

### Approved list (user approval 2026-12-13, P3)
The full list with a one-line reason per site is `configs/sites.yaml`. Evidence: `results/phase3/site_probe.json` (43 candidates × 3 visits through the tunnel with the real visit procedure and quality rules) and `site_probe_code_spares.json` (5 × 3).

| Monitored group (look-alikes) | Sites |
|---|---|
| lang | python, rust, go |
| distro | debian, ubuntu, archlinux |
| code | github, codeberg, bitbucket |
| reference | wikipedia, archive, arxiv |

Unmonitored (20): torproject, eff, signal, mozilla, apache, letsencrypt, owasp (org) · nodejs, ruby, fedora, kernel, mdn, w3c, postgresql (dev, incl. hard negatives for the lang/distro groups) · bbc, isro, who (news/agency) · duckduckgo, openstreetmap, xkcd (web).

- **Changed after the probe:** gitlab → bitbucket (gitlab hit the 30 s trace cap on 2/3 visits); nasa → isro (nasa hit the 20 000-packet cap on 3/3, ~26 MB per load, i.e. autoplay media).
- **Spares that failed the probe:** sourcehut and hackernews (below the observer's 50-packet floor), stackoverflow (HTTP error: bot challenge), npr (consent wall), thehindu (trace cap 1/3).
- **Watch:** archlinux is very light (probe 59–64 packets against the observer's 50-packet floor). If a visit falls under the floor, it is quarantined as `no_segment` and retried.

