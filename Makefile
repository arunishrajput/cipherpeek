.DEFAULT_GOAL := help
.PHONY: help setup lint fmt test test-int test-live doctor clean certs dirs up down logs ps rebuild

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

dirs: ## Create the gitignored data/ and artifacts/ dirs the observer mounts
	mkdir -p data artifacts

certs: ## Create the exit TLS cert + pinned fingerprint in certs/ (keeps existing ones)
	uv run cipherpeek tunnel gen-certs --if-missing

up: certs dirs ## Build (cached) and start client, exit + observer; returns once all are healthy
	$(COMPOSE) up -d --build --wait

down: ## Stop and remove the stack's containers and networks
	$(COMPOSE_ALL) down --remove-orphans

logs: ## Recent logs of every service (make logs ARGS=-f to follow)
	$(COMPOSE_ALL) logs --tail=200 $(ARGS)

ps: ## Service status and health
	$(COMPOSE_ALL) ps

rebuild: certs dirs ## Rebuild the image and recreate the running containers
	$(COMPOSE) build
	$(COMPOSE) up -d --force-recreate --wait

doctor: ## Check the toolchain and Docker health
	@./scripts/doctor.sh

clean: ## Remove caches and build output (never touches data/, artifacts/ or certs/)
	rm -rf .pytest_cache .ruff_cache .hypothesis dashboard/web/dist
	find . -path ./.venv -prune -o -type d -name __pycache__ -print -exec rm -rf {} +
