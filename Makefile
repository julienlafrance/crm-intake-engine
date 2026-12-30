.DEFAULT_GOAL := help
.PHONY: help install demo demo-live test mutants lint clean

help:      ## List the targets
	@grep -E '^[a-zA-Z_-]+:.*## ' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-10s %s\n", $$1, $$2}'

install:   ## Create the environment from the lock file
	uv sync --locked

demo:      ## Offline demonstration on the invented fund, compared with its recorded output
	uv run --no-sync python -m demo.run

demo-live: ## The same sources read by the real agents (needs ANTHROPIC_API_KEY, costs money)
	uv run --no-sync python -m demo.live

test:      ## Run the tests (no network, no account)
	uv run --no-sync pytest

mutants:   ## Remove each rule in turn and check that the tests notice
	uv run --no-sync python tools/break_rules.py

lint:      ## Static checks
	uv run --no-sync ruff check .
	uv run --no-sync ruff format --check .

clean:     ## Remove the environment and the caches
	rm -rf .venv .pytest_cache .ruff_cache
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
