# CipherPeek — Dataset & Collection Protocol

> Implements brief §5.3, §6.2–6.3, §6.6 and §15. Phase 3 finalizes this file with the flags, sites and dates actually used.

## 1. What a trace is
One page load, as seen by the observer on the tunnel link: a sequence of `(t, direction, length)` rows cut by the shared segmenter (`ARCHITECTURE.md` §9). The trace is stored as one Parquet file with exactly those three columns (§7). Labels and metadata live separately in the index.

## 2. Visit lifecycle (one slot)
1. Wait until the observer reports the tunnel idle ≥ `idle_gap_s` + margin (`GET /idle`). `/idle` counts only packets already parsed, so confirm with a second reading one drain margin later (ARCHITECTURE §10). `idle_gap_s` is 2.5 s (ADR-004).
2. Arm recording: `POST /record/arm {trace_id, rel_path, timeout_s}`. The path (`traces/<env>/<mode_tag>/<round_id>/<trace_id>.parquet`) contains no site name. The observer records the next kept segment that starts after arming.
3. Launch a **fresh** Chromium (new temp profile) through SOCKS5.
4. Navigate to the site URL (timeout); wait for the `load` event; dwell for `dwell_s`.
5. Read page metadata: HTTP status, whether the final host matches, `page_load_ms` (Navigation Timing), and consent/captcha heuristics (booleans).
6. Close the browser and delete the profile.
7. Fetch the segment result (`GET /record/{trace_id}`), then validate (§5).
8. Append the index line: `status: ok`, or `quarantined` with a reason (the trace file moves to `data/quarantine/`).

## 3. Browser configuration (FR-C1, FR-C2)
- **Binary:** Playwright-bundled Chromium, the **same binary and mode for collection and demo** (ADR-011). Use `channel="chromium"` (full Chromium, new headless mode), not the separate headless shell. The version is recorded per trace.
- **State:** a fresh `user_data_dir` per visit (no cache, cookies, history or service workers); `service_workers="block"`; fixed viewport (1366×768), locale `en-US`, timezone `Asia/Kolkata`.
- **Proxy & DNS:** `--proxy-server=socks5://127.0.0.1:1080` and `--host-resolver-rules="MAP * ~NOTFOUND , EXCLUDE 127.0.0.1"`, so all DNS is remote (at the exit) and the host never resolves site names.
- **Noise disabled** (starting list, to be verified against the installed Chromium version in P3 and corrected here):

| Flag / pref | Why |
|---|---|
| `--disable-quic` | No HTTP/3; QUIC can't go through SOCKS anyway (brief §6.3) |
| `--disable-background-networking` | Stops background requests (variations, etc.) |
| `--disable-component-update` | No component updater traffic |
| `--disable-sync`, `--no-first-run`, `--no-default-browser-check` | No sync, sign-in or first-run pages |
| `--disable-domain-reliability`, `--no-pings`, `--metrics-recording-only`, `--disable-breakpad` | No telemetry or reporting |
| `--disable-client-side-phishing-detection`, pref `safebrowsing.enabled=false` | Safe Browsing off |
| pref `net.network_prediction_options=2`, `--dns-prefetch-disable` | No prefetch or preconnect |
| `--disable-features=OptimizationHints,MediaRouter,Translate,AutofillServerCommunication,InterestFeedContentSuggestions` | Misc. background services |
| `--disable-default-apps`, `--disable-extensions`, `--mute-audio` | No extensions or default apps |

- **Verification:** the leak check (§6) is the ground truth. If any background connection still appears, add the corresponding flag here.

## 4. Rounds, slots and labels
- A **round** is one pass in which every monitored site gets `visits` slots and every unmonitored site gets `unmonitored_visits` slots, in an order shuffled per round (seeded). Rounds are numbered `r01…r05`.
- Each round is tagged with `env` (network environment, e.g. `home-wifi`, `venue`) and the collection date. Collecting a new round later (site drift) just appends more rounds with new dates.
- Labels (`site_id`) come from the collector's slot plan, never from the traffic.

## 5. Quality & quarantine (FR-C4)
| Check | Rule (thresholds in `configs/collector.yaml`) |
|---|---|
| Navigation | timeout or `net::ERR_*` → quarantine `nav_error` |
| HTTP | status ≥ 400 → `http_error` |
| Final host | redirected to an unexpected domain → `offsite_redirect` |
| Captcha / consent wall | keyword/selector heuristics on title/DOM (boolean only) → `captcha` / `consent` |
| Size | `n_packets < min_packets` or `bytes_in < min_bytes_in` → `too_small` |
| Cap | `max_trace_s` or `max_packets` hit → flag `cap_hit` (kept or quarantined per config) |
| Noise | segment started before navigation (traffic from elsewhere) → `noise_start` |
| Segment missing | no segment within the timeout → `no_segment` |

Each slot gets up to 2 retries. Quarantine reasons are counted in the dataset report. Sites with high quarantine rates are flagged for replacement.

## 6. Leak verification (FR-C6, brief §6.3)
`cipherpeek collect leakcheck` runs N visits with `--log-net-log=<tmp>`, then parses the net-logs and asserts that **every** socket connects to `127.0.0.1:1080` (SOCKS). It checks for no direct TCP, no host DNS, and no QUIC/UDP. Output: `results/phase3/leakcheck.json` (counts only). The net-logs contain hostnames, so they stay in a temp dir, are gitignored, and are deleted after parsing.

## 7. Storage layout & index schema
```
data/
├── traces/<env>/<mode_tag>/<round_id>/<trace_id>.parquet   # columns: t (float64), direction (int8), length (int32)
├── quarantine/<env>/<mode_tag>/<round_id>/<trace_id>.parquet
├── index.jsonl                                             # one JSON object per slot attempt (append-only)
└── archives/                                               # packed datasets for release upload
```
**Index fields:** `trace_id`, `site_id`, `kind` (monitored|unmonitored|parity|overhead|calib), `mode_tag`, `mode`, `defense_config_id`, `round_id`, `slot`, `attempt`, `env`, `collected_at` (ISO), `status`, `reject_reason`, `n_packets`, `bytes_out`, `bytes_in`, `duration_s`, `cap_hit`, `page_load_ms`, `http_status`, `final_host_ok`, `chromium_version`, `collector_version`, `segmenter_version`, `tunnel_counters` (real/wire up/down during the trace), `shaping_delay_ms`.
The index is written only by the collector, and the observer never reads it (`THREAT_MODEL.md` §5, item 6). Page metadata is used only for quality checks and TO, **never** as features.

## 8. Mode tags & defense config ids
- `m0`: Mode 0.
- `m1-<cfg>` / `m2-<cfg>`: `<cfg>` is the first 8 hex digits of the SHA-256 of the canonical JSON of that mode's parameters (`configs/tunnel.yaml` section). The parameters themselves are written to `data/defense_configs/<cfg>.json`.

## 9. Backup & restore
- Pack: `cipherpeek data pack --mode-tag <tag>` → `data/archives/cipherpeek-data-<tag>-<env>-<date>.tar.zst` + `.sha256` (traces + the matching index lines + defense configs).
- Upload: `gh release create data-<tag>-<env>-<date> <archive> <sha256> --notes "<counts summary>"` (private repo).
- Restore: `gh release download <tag> -D data/archives && cipherpeek data unpack <archive>` (verifies the sha256 and merges index lines without duplicates). Phase 3 tests this once.
- Models (`artifacts/models/`) can be packed and released the same way before the demo (`models-<date>`).

## 10. Drift & re-collection (brief §6.5–6.6)
- Rounds carry dates and an `env`, so new rounds can be added without disturbing old ones. Evaluations select by env and date range.
- Venue calibration (`calib-<env>`) is small by design (P11).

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

The final list, with a one-line reason per site, is recorded in `configs/sites.yaml` and summarised here after user approval (P3).
