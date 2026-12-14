.DEFAULT_GOAL := help
.PHONY: help setup lint fmt test test-int test-live doctor clean certs dirs up up-offline down logs ps rebuild web web-dev console eval preflight playlists replay-host calibrate calibrate-apply models-no-timing restore-data

COMPOSE = docker compose -f deploy/compose.yaml
# Include the `test` profile (origin) so down/ps/logs see every service.
COMPOSE_ALL = $(COMPOSE) --profile test

# pytest exits with 5 when it collects no tests. That is expected until a phase adds
# integration or live tests, so those targets accept it.
NO_TESTS_OK = || { rc=$$?; [ $$rc -eq 5 ] && echo "(no tests collected for this marker yet)" || exit $$rc; }

help: ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN{FS=":.*?## "}{printf "  %-10s %s\n", $$1, $$2}'

setup: ## uv sync + install Playwright Chromium
	uv sync
	uv run playwright install chromium

lint: ## Ruff lint + format check
	uv run ruff check .
	uv run ruff format --check .

fmt: ## Ruff format + autofix lint
	uv run ruff format .
	uv run ruff check --fix .

test: ## Unit + static threat-model tests (what CI runs)
	uv run pytest

test-int: certs dirs ## Integration tests: starts the stack + test origin, then runs them
	$(COMPOSE_ALL) up -d --build --wait
	uv run pytest -m integration $(NO_TESTS_OK)

test-live: ## Live tests (needs internet + real sites)
	uv run pytest -m live $(NO_TESTS_OK)

eval: ## Regenerate every offline result + the index from the stored traces (cipherpeek eval all)
	uv run cipherpeek eval all

dirs: ## Create the gitignored data/ and artifacts/ dirs the observer mounts
	mkdir -p data artifacts

certs: ## Create the exit TLS cert + pinned fingerprint in certs/ (keeps existing ones)
	uv run cipherpeek tunnel gen-certs --if-missing

up: certs dirs ## Build (cached) and start client, exit + observer; returns once all are healthy
	$(COMPOSE) up -d --build --wait

up-offline: certs dirs ## Rung B without internet: start the already-built image (no build, no registry)
	$(COMPOSE) up -d --no-build --wait

down: ## Stop and remove the stack's containers and networks
	$(COMPOSE_ALL) down --remove-orphans

logs: ## Recent logs of every service (make logs ARGS=-f to follow)
	$(COMPOSE_ALL) logs --tail=200 $(ARGS)

ps: ## Service status and health
	$(COMPOSE_ALL) ps

rebuild: certs dirs ## Rebuild the image and recreate the running containers
	$(COMPOSE) build
	$(COMPOSE) up -d --force-recreate --wait

web: ## Build the dashboard UI into dashboard/web/dist (served by the console)
	cd dashboard/web && npm ci --no-audit --no-fund && npm run build

web-dev: ## Vite dev server on :5173 (proxies /api, /ws, /results to the console on :8080)
	cd dashboard/web && npm run dev

console: ## Serve the dashboard at http://127.0.0.1:8080 (run make web first)
	uv run cipherpeek console serve

preflight: ## Is the demo ready? PASS/FAIL per check (PROFILE=live|replay|host, SITE=<id>)
	uv run cipherpeek preflight --profile $(or $(PROFILE),live) $(if $(SITE),--site $(SITE))

playlists: ## Write the act replay playlists (configs/demo.yaml) into data/playlists/
	uv run cipherpeek demo playlists

replay-host: ## Rung C: host-only observer replaying an act playlist, no Docker (ACT=act1|act2|act3)
	uv run cipherpeek observer serve --source replay --playlist data/playlists/$(or $(ACT),act1).json

calibrate: ## Venue calibration: collect per demo mode on this network, then evaluate (ENV=<venue>)
	@test -n "$(ENV)" || { echo "usage: make calibrate ENV=<venue>"; exit 2; }
	caffeinate -i ./scripts/calibrate.sh $(ENV)

calibrate-apply: ## Put the home + venue models live (ENV=<venue>), then make up
	@test -n "$(ENV)" || { echo "usage: make calibrate-apply ENV=<venue>"; exit 2; }
	uv run cipherpeek calibrate apply --env $(ENV)

models-no-timing: ## The no-calibration option: timing-free home models live, then make up
	uv run cipherpeek calibrate apply --no-timing

restore-data: ## Download + unpack every dataset release (configs/results.yaml) into data/
	./scripts/restore_data.sh

doctor: ## Check the toolchain and Docker health
	@./scripts/doctor.sh

clean: ## Remove caches and build output (never touches data/, artifacts/ or certs/)
	rm -rf .pytest_cache .ruff_cache .hypothesis dashboard/web/dist
	find . -path ./.venv -prune -o -type d -name __pycache__ -print -exec rm -rf {} +
