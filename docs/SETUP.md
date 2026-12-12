# CipherPeek — Machine Setup & Manual Steps

> Phase 0 verifies every step here and corrects this file with exact versions. Steps marked 👤 need **you** (the user). Claude will pause, show the steps and wait for your "done".
> Tip: if Claude asks you to run a terminal command, type it in the Claude Code prompt with a leading `!` (e.g. `! docker info`). The output then appears in the session automatically.

## 1. Machine snapshot (checked 2026-12-12, planning session)
| Item | Found |
|---|---|
| macOS | 27.2.1, Apple M4 Pro (arm64), 24 GB RAM |
| git | 2.54.0, user.name set, default branch `main` |
| GitHub CLI | gh 2.107.0, logged in (keyring), HTTPS protocol |
| uv | 0.13.14 (Homebrew) |
| Python | 3.11.16 and 3.15.3 present. The project pins **3.12**, which uv downloads automatically |
| Docker | Docker Desktop installed (engine 29.10.1), **not running** at check time |
| tshark | 5.0.0 (host). Host capture isn't used; capture runs inside containers |
| BPF permission | user is in `access_bpf` (ChmodBPF installed) |
| Node | v26.8.2, npm 11.19.1, pnpm 11.21.0 |
| Browsers | Playwright Chromium builds cached; Google Chrome, Brave and Firefox installed |
| VM | UTM installed (fallback only, §6) |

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

## 4. Verification
After Phase 0: `make doctor` prints a PASS/FAIL table for every tool and for Docker's resources. Every row must be PASS.

## 5. Fresh-machine quickstart (finalized in Phase 11)
```bash
# prerequisites: Docker Desktop running, gh logged in
git clone https://github.com/<you>/cipherpeek.git && cd cipherpeek
make setup          # uv sync + Playwright Chromium
make doctor         # all PASS
make certs          # tunnel TLS certificate (P1+)
make up             # client + exit + observer containers (P1+)
# restore datasets / models from GitHub releases (see docs/DATASET.md §9)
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
