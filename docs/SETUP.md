# CipherPeek — Machine Setup & Manual Steps

> Phase 0 verified every step here on 2026-12-12 (exact versions in §1). Steps marked 👤 need **you** (the user). Claude will pause, show the steps and wait for your "done".
> Tip: if Claude asks you to run a terminal command, type it in the Claude Code prompt with a leading `!` (e.g. `! docker info`). The output then appears in the session automatically.

## 1. Machine snapshot (verified 2026-12-12, Phase 0)
| Item | Verified |
|---|---|
| macOS | 27.2.1, Apple M4 Pro (arm64), 24 GB RAM |
| git | 2.54.0, default branch `main` |
| GitHub CLI | gh 2.107.0, logged in (keyring), HTTPS protocol. Repo: private `cipherpeek` |
| uv | 0.13.14 (Homebrew) |
| Python | **3.12.14** (uv-managed, pinned by `.python-version` = `3.12`). Host also has 3.11 and 3.15, unused |
| Key Python packages | from `uv.lock`: playwright 1.66.0, xgboost 3.4.1, pyarrow 26.0.1, scikit-learn 1.10.0, pandas 3.1.2, numpy 2.5.5, fastapi 0.168.0, pydantic 2.14.4, typer 0.29.3, pytest 9.2.0, ruff 0.17.7, hypothesis 6.173.2. All arm64 wheels installed with no pins needed |
| Docker | Docker Desktop, engine **29.10.1**, Compose **v5.8.1**, VM kernel `7.0.14-linuxkit`. Resources: 12 CPUs, 15 360 MiB memory (`docker info` reports 14.6 GiB), disk limit left at the Docker Desktop default. "Start when you sign in" is **off** (turn it on before demo day, §3A step 6) |
| Base image | `cipherpeek/base:dev` (arm64) from `python:3.12-slim-bookworm`: Python 3.12.16, TShark 4.0.17, iperf 3.12, ethtool 6.1, plus tcpdump, iproute2, procps, curl. Since P1 it also holds the cipherpeek package + locked deps (uv 0.13.14), built from the repo root by `make up`; the first build takes ~2.5 min |
| tshark (host) | 5.0.0. Host capture isn't used; capture runs inside containers |
| BPF permission | user is in `access_bpf` (ChmodBPF installed) |
| Node | v26.8.2, npm 11.19.1, pnpm 11.21.0 |
| Browser | Playwright Chromium build 1259 = **Chromium 160.0.8195.19**, launched as full Chromium (`channel="chromium"`, ADR-011) |
| VM | UTM installed (fallback only, §6). Not needed: the Phase 0 spike passed |

## 2. Tools required
| Tool | Why | Install if missing |
|---|---|---|
| git, gh | version control, GitHub repo + releases | `brew install git gh` then `gh auth login` |
| uv | Python + dependencies | `brew install uv` |
| Docker Desktop | runs client / exit / observer containers | download from docker.com (Apple Silicon build) |
| Node + npm | builds the dashboard (Phase 6+) | `brew install node` |
| Playwright Chromium | collector + demo browser | `make setup` (runs `uv run playwright install chromium`) |

## 3. 👤 Manual steps

### A. Start Docker Desktop and give it enough resources (Phase 0)
1. Open **Finder → Applications → Docker** (or press ⌘-Space, type "Docker", press Enter).
2. If it's the first launch, accept the terms, choose "Use recommended settings", and skip sign-in (no account is needed).
3. Wait until the Docker whale icon in the menu bar stops animating and the Docker Desktop window shows **"Engine running"** (bottom-left).
4. Click the **gear icon (Settings) → Resources → Advanced**, and set:
   - **CPUs:** 6 or more
   - **Memory:** 8 GB or more
   - **Swap:** 1 GB
   - **Virtual disk limit:** 64 GB or more
5. Click **Apply & restart** and wait for "Engine running" again.
6. *(Recommended for demo day)* Settings → **General** → tick **"Start Docker Desktop when you sign in to your computer"**.
7. Tell Claude "Docker is running". Claude will verify with `docker info`.

### B. Keep the Mac awake during long collection runs (Phases 3, 7, 9)
1. **System Settings → Battery → Options…** → turn **on** "Prevent automatic sleeping on power adapter when the display is off".
   *Accepted alternative (in use since 2026-12-13):* Raycast's **Caffeinate** (indefinite). It runs `caffeinate -dmi` under Raycast Backend. It only works while Raycast keeps it on, so turn it back on after a restart or after quitting Raycast. Claude verifies with `pmset -g assertions`, which should list `PreventUserIdleSystemSleep` from that caffeinate process.
2. Keep the charger connected and the lid **open** (closing the lid sleeps the Mac unless an external display is attached).
3. Claude wraps long jobs in `caffeinate -i` as extra protection. Don't quit Docker Desktop while a run is in progress.

### C. GitHub login (only if Claude reports it has expired)
1. In the Claude Code prompt, run `! gh auth login`.
2. Choose **GitHub.com → HTTPS → Yes (authenticate Git) → Login with a web browser**, copy the one-time code, and paste it in the browser page that opens.
3. Tell Claude "done". Claude verifies with `gh auth status`.

### D. macOS permission prompts (if they appear)
- If macOS asks whether **Terminal / your IDE / Claude** may "find devices on your local network", click **Allow**. The dashboard and tunnel only use `127.0.0.1`, but some tools trigger the prompt anyway.
- If macOS asks for permission for **Chromium** to accept incoming connections, click **Allow**.

### E. Backup demo video (Phase 11)
1. Press **⌘⇧5** → choose **Record Entire Screen** → **Options** → pick a microphone if you want narration → **Record**.
2. Run the demo following `DEMO_RUNBOOK.md`.
3. Stop with the ■ button in the menu bar. The video is saved to the Desktop. Keep it outside the repo, or ask Claude to upload it as a release asset.

### F. GitHub Actions billing hold (only if CI runs are "not started")
GitHub refuses to start Actions jobs on private repos while the account has a failed payment or a spending limit of $0 with no free minutes left.
1. Open **github.com → your avatar (top right) → Settings → Billing and licensing** (or go to `https://github.com/settings/billing`).
2. If a banner says a payment failed, click it and update the payment method, or remove the failed charge/plan.
3. Under **Budgets and alerts** (or **Spending limits**), check that Actions isn't capped at $0 if the free minutes are used up. Private repos on the Free plan include 2 000 Actions minutes per month.
4. Tell Claude "billing fixed". Claude re-runs CI with `gh run rerun --failed` / a new push and checks it with `gh run watch`.

## 4. Verification
- `make doctor` prints a PASS/FAIL table for every tool and for Docker's resources. Every row must be PASS. Thresholds (env-overridable): Docker CPUs ≥ 6, Docker memory ≥ 7.5 GiB (an 8 GB setting shows as ~7.6 GiB), free disk ≥ 20 GB.
- `make setup` then `uv run python scripts/smoke_browser.py` prints `title: Example Domain` and the Chromium version.
- `./scripts/spike_mtu.sh` (about 3–4 minutes) re-runs the MTU/offload spike and rewrites `results/spike/`. Its verdict must be PASS.

### Phase 0 surprises (2026-12-12)
- **Offloads matter a lot on Docker Desktop.** With default offloads (TSO/GSO on), captures on the bridge show 65 226-byte "frames" on both the sender and the receiver side. Turning TSO/GSO/GRO off on **both** containers gives a maximum frame.len of 1514 and tcp.len of 1448. Throughput drops from about 80 to about 9 Gbit/s, still far above browsing needs. Evidence: `results/spike/mtu_offload.json`.
- **tshark's live capture writes a temporary pcapng** (`/tmp/wireshark_<if>XXXX.pcapng`) inside the container. The spike deletes it. Phase 2's observer must avoid storing it (e.g. `dumpcap -w - | tshark -r -`, or a tmpfs that is wiped).
- **tshark keeps dissecting after SIGINT.** At ~4 M packets per run it took over a minute to drain its backlog, so scripts must wait for its final `N packets captured` line before reading the output.
- **GitHub Actions was blocked by account billing** on the first push ("recent account payments have failed or your spending limit needs to be increased"). The fix is in §3F.
- Docker Compose now reports version 5.x (v5.8.1). It is still the Compose v2 plugin CLI (`docker compose`).


### Phase 1 notes (2026-12-13)
- **Image size.** `docker image ls` reports ~3 GB for `cipherpeek/base:dev`. Docker Desktop's containerd image store counts both the compressed layers and the unpacked snapshot; the venv itself is ~1 GB. xgboost's Linux-only GPU dependency `nvidia-nccl-cu13` (~200 MB) is skipped in the image (`--no-install-package`). A CPU fit was checked to work without it.
- **Certificates are bind-mounted as single files** with `create_host_path: false`, so `make up` fails clearly if `certs/` is missing instead of Docker creating empty directories. `make up` and `make test-int` run `make certs` first, which keeps existing certs.
- **Docker Desktop's published-port proxy** sits between the host and the client container. It is the local SOCKS hop, not the observed link. Tests that measure packet sizes run their probe *inside* the client container, so this proxy can't re-chunk writes.
- **Live smoke site list.** The first run used gnu.org, which answered HTTP 429 (anti-crawler rate limiting) to a single headless visit, so it was replaced with debian.org. Phase 3 still asks the user to approve the real dataset sites.

### Phase 2 notes (2026-12-13)
- **The observer shares the client's network namespace** (`network_mode: service:client`). If the `client` container is recreated, the observer must be recreated too; `make up` does that. Restarting only `exit` (as the resilience tests do) doesn't affect it.
- **The observer's root filesystem is read-only.** `/tmp` is a RAM tmpfs, `data/` is mounted read-write (trace files only) and `artifacts/` read-only. `make up`/`make test-int` create both directories first (`make dirs`). The capture process (tcpdump) drops root to its own `tcpdump` user after opening the interface.
- **Capture uses tcpdump, not dumpcap.** dumpcap 4.0 has no immediate mode, so libpcap's block timeout held packets back by up to 250 ms. `tcpdump --immediate-mode -U` hands them over at once (ADR-003, `results/phase2/capture_latency.json`).
- **`GET /idle` counts from the last packet the observer has parsed.** A packet still in the capture pipe isn't counted yet, so a caller that needs real silence takes two readings one drain margin apart (`wait_observer_idle` in `tests/integration/stackutil.py`; the collector will do the same in P3).
- **`pipeline_lag_s.max` in `/status` is cumulative since the observer started.** A bulk transfer (e.g. the 50 MB integration download) raises it; restart the observer before a measurement that needs a clean max (the segmentation probe does).
- **Files the background probe writes under `logs/` can read as empty from a sandboxed shell** while the job holds them open. The results JSON is the output that matters.

### Phase 3 notes (2026-12-13)
- **Chromium keeps only the last `--disable-features` switch**, and Playwright passes its own first. Never add a second copy: put extra features in `configs/collector.yaml: browser.disable_features`, which already merges Playwright 1.66's list. If a Playwright upgrade changes its list, the collector's preflight fails with the missing names; copy them into that list.
- **Secure DNS must stay off** (`browser.local_state: dns_over_https.mode: "off"`, a *Local State* pref; in `Default/Preferences` it has no effect). Otherwise Chrome may auto-upgrade to DoH on networks whose DNS server is a known DoH provider, and its probe queries try direct connections.
- **Headless Chromium says `HeadlessChrome` in its user agent.** The launcher sends the headed UA in both modes. Any demo browser must go through `cipherpeek.collector.browser.Launcher`.
- **Collection is slow by design.** Each visit waits for a quiet tunnel, then keeps the page open until its trace has ended (≥ 2.5 s of silence). Probe visits took ~14 s on average. Long runs go in the background under `caffeinate -i` via `scripts/collect_resilient.sh`, with AC power connected (`pmset -g batt`).
- **Nothing else may use the tunnel during a collection** (another browser through `127.0.0.1:1080`, `make test-int`, a probe or a leak check): the extra traffic would land in traces. `noise_start`/`late_start` catch some of it, not all.
- **`data/` deletions need the user.** The collector never deletes data; quarantined traces are moved, not removed.

### Phase 4 notes (2026-12-13)
- **No new dependencies.** scikit-learn, xgboost, joblib and matplotlib were already locked in P0.
- **Order of commands on a fresh machine:**
  1. restore the dataset (DATASET §9);
  2. `uv run cipherpeek train --env home-wifi --mode-tag m0` (~20 s; writes `artifacts/models/` + `configs/live.yaml`);
  3. `uv run cipherpeek eval exp1` (~1 min), `… eval exp4` (~1 min) and `… eval latency` (needs the trained models).
- **Fits run in parallel processes**, all cores by default (`configs/models.yaml: search.n_jobs`), each fit single-threaded, so the results are identical whatever the core count. The machine is busy for about a minute per experiment.
- **`artifacts/` is gitignored**, like `data/`. Models are cheap to retrain from the dataset, so they are not backed up separately. `artifacts/features/` is a cache and safe to delete.
- **Changing the feature extractor** means:
  1. bump `FEATURE_ALGO` in `src/cipherpeek/features/tabular.py`;
  2. `uv run python tests/unit/test_features_tabular.py --regen`;
  3. retrain and re-run the experiments. The registry refuses old models.

### Phase 5 notes (2026-12-13)
- **No new dependencies.** The WebSocket recorder for `eval live-e2e` uses `websockets.sync` (already locked, 17.4).
- **Models in the container:** the observer mounts `artifacts/` read-only and loads `configs/live.yaml`'s models at start-up (`curl -s 127.0.0.1:7002/models`). The scikit-learn/XGBoost pickles trained on the macOS host load in the Linux container because both use the same `uv.lock` versions. After `cipherpeek train`, run `make up` (it rebuilds the image, which carries `configs/live.yaml`).
- **Headed browser windows:** `demo visit`, `eval live-e2e` and the headed parity rounds open real Chromium windows on the Mac's screen, one per visit. Don't click in them or use the tunnel meanwhile.
- **`observer tail` into a file:** set `PYTHONUNBUFFERED=1`, or the lines sit in Python's buffer until the process exits.
- **Host-only replay** binds `127.0.0.1:7002`, the same port the stack publishes, so stop the stack first (`make down`).

### Phase 6 notes (2026-12-13)
- **Dashboard toolchain:** Node v26.8.2 / npm 11.19.1 (already checked by `make doctor`). `dashboard/web` pins Vite 8.4, React 19.3, TypeScript 7.0 and the `@fontsource` fonts (B612, B612 Mono, Barlow Condensed) in `package-lock.json`; `make web` runs `npm ci` + `npm run build` (type-check + Vite) into `dashboard/web/dist/` (gitignored). No runtime CDN: fonts and assets are bundled.
- **Run it:** `make up`, `make web`, then `uv run cipherpeek console serve` (or `make console`) and open `http://127.0.0.1:8080` in a normal browser tab (full screen on the projector). `make web-dev` serves the UI with hot reload on :5173 and proxies `/api`, `/ws`, `/results` to a running console.
- **Judge visits from the site picker** open the headed demo Chromium on the Mac's main screen (one window per visit, closed automatically). The first visit after `console serve` takes a few seconds longer (the launcher preflight).
- **After this phase, `make up` once:** the client's `/status` gained `supported_modes` (the image must be rebuilt for the dashboard's mode buttons to read it; until then the console assumes the current mode only).
- **Screenshots:** `uv run python scripts/dashboard_screens.py` (stack up, internet, ~3 min; two headed visits) rewrites `docs/screenshots/p6-*.png`; `--act1 github,rust,debian` repeats the Act 1 rehearsal → `results/phase6/act1_rehearsal.json`.

### Phase 7 notes (2026-12-13)
- **No new tools or dependencies.** The shaper, policies and CONTROL messages are pure Python in the existing package.
- **Mode switching:**
  - by hand, `curl -s -XPUT 127.0.0.1:7001/mode -H 'content-type: application/json' -d '{"mode":1}'` switches both tunnel ends live (`{"mode":0}` switches back);
  - `curl -s 127.0.0.1:7001/status` shows `mode_client`, `mode_exit`, `mode_tag` and `synced`;
  - the dashboard's **Tunnel mode** buttons do the same.
- **Every session starts in Mode 0.** After `make up`, a restart or a reconnect, the tunnel is in Mode 0 unless the client is told otherwise. The client re-applies its own mode after a reconnect. A `collect run` with an `m1-…` tag switches the tunnel itself.
- **Changing `configs/tunnel.yaml` → `shaping.mode1`, or Mode 1's code (bump `Mode1NaivePadding.ALGO`), creates a new mode tag.** Run `make up` so both ends get it. Collect and train under the new tag; old Mode 1 models no longer match.
- **Integration tests switch modes:** `tests/integration/test_mode_switching.py` puts the tunnel back in Mode 0 when it finishes. Don't run them during a collection.
- **Mode 0 regression evidence:** `uv run python scripts/shaper_regression.py capture --label pre-a|pre-b|post` + `… compare` (needs the test origin) → `results/phase7/mode0_regression.json`.

## 5. Fresh-machine quickstart (final, Phase 11)
The README's "Fresh machine setup" is the source of truth. Verified in P11 (2026-12-14): a fresh clone from GitHub in a temp dir → `make setup` + `make test` green (the one skip is the Mode 2 book test until `cipherpeek mode2 build` has run).
```bash
# prerequisites: Docker Desktop running, gh logged in (§3A, §3C)
git clone https://github.com/arunishrajput/cipherpeek.git && cd cipherpeek
make setup          # uv sync + Playwright Chromium
make test           # unit + threat-model tests
make doctor         # all PASS
make restore-data   # every dataset release -> data/ (DATASET §9)
make eval           # trains the live models + regenerates results/ (~30 min the first time)
uv run cipherpeek mode2 build   # Mode 2 template books (artifacts/mode2/)
make certs && make up
make web && make playlists
make console        # keep open; then in a second terminal:
make preflight      # demo readiness (P11)
```

## 6. Fallback: UTM Linux VM (only if the Phase 0 spike fails)
Use this only if Docker Desktop can't produce realistic packet sizes even with offloads disabled. Claude will re-plan ADR-002 with you before doing any of it.
1. Download an **Ubuntu Server 24.04 LTS ARM64** ISO.
2. UTM → **Create a New Virtual Machine → Virtualize → Linux** → select the ISO → 4 CPUs, 8 GB RAM, 40 GB disk → network mode **Shared Network**.
3. Install Ubuntu (default options, enable the OpenSSH server).
4. Inside the VM, install Docker Engine (`curl -fsSL https://get.docker.com | sh`) and run the CipherPeek stack there. Port forwarding to the Mac is set up by Claude.
5. Re-run the MTU/offload spike inside the VM.

## 7. Troubleshooting
| Symptom | Fix |
|---|---|
| `Cannot connect to the Docker daemon` | Docker Desktop isn't running: see §3A |
| `docker compose` not found | Docker Desktop is too old; update it (Compose v2 ships with it) |
| `gh: authentication required` | §3C |
| Playwright says the browser is missing | `make setup` |
| Collection stopped overnight | The Mac slept: see §3B. Then tell Claude "resume". Collection picks up where it stopped |
