.DEFAULT_GOAL := help
.PHONY: help setup lint fmt test test-int test-live doctor clean certs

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

test-int: ## Integration tests (needs the Docker stack)
	uv run pytest -m integration $(NO_TESTS_OK)

test-live: ## Live tests (needs internet + real sites)
	uv run pytest -m live $(NO_TESTS_OK)

certs: ## Create the exit TLS cert + pinned fingerprint in certs/ (keeps existing ones)
	uv run cipherpeek tunnel gen-certs --if-missing

doctor: ## Check the toolchain and Docker health
	@./scripts/doctor.sh

clean: ## Remove caches and build output (never touches data/, artifacts/ or certs/)
	rm -rf .pytest_cache .ruff_cache .hypothesis dashboard/web/dist
	find . -path ./.venv -prune -o -type d -name __pycache__ -print -exec rm -rf {} +
