.DEFAULT_GOAL := help
.PHONY: help install lint format typecheck test check refresh eval eval-regression eval-regression-rescore eval-models eval-charts mcp web serve

help: ## List available targets
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*## "}; {printf "  %-12s %s\n", $$1, $$2}'

install: ## Install the project and dev tools into .venv
	uv sync --locked

lint: ## Check style and common bugs
	uv run ruff check .
	uv run ruff format --check .

format: ## Apply formatting and safe lint fixes
	uv run ruff format .
	uv run ruff check --fix .

typecheck: ## Run mypy in strict mode
	uv run mypy

test: ## Run the test suite with coverage
	uv run pytest --cov=airport_agent --cov-report=term-missing

check: lint typecheck test ## Everything CI runs

refresh: ## Rebuild data/snapshot from the public sources (downloads ~400 MB, takes minutes)
	uv run python -m airport_agent.data.refresh

eval: ## Compare the agent with a no-tools baseline (needs OPENAI_API_KEY; writes docs/eval-results.md)
	uv run python -m airport_agent.evals.run

eval-regression: ## Targeted regression cases, agent only (needs OPENAI_API_KEY; writes docs/eval-regression.md)
	uv run python -m airport_agent.evals.run --golden evals/regression.yaml --no-baseline --out-md docs/eval-regression.md --out-json evals/results/regression.json

eval-regression-rescore: ## Re-score the saved regression answers with the current scorer and cases (no API calls)
	uv run python -m airport_agent.evals.rescore --write --cases evals/regression.yaml --results-json evals/results/regression.json --results-md docs/eval-regression.md

eval-models: ## Run the golden set on each model in evals/models.yaml (needs OPENAI_API_KEY; writes docs/eval-models.md)
	uv run python -m airport_agent.evals.models

eval-charts: ## Redraw the README eval charts from evals/results (no API calls; writes docs/images/eval-*.svg)
	uv run python -m airport_agent.evals.charts

mcp: ## Serve the agent tools over MCP (stdio) for an MCP client
	uv run airport-agent-mcp

web: ## Build the chat UI into web/dist (needs Node 22+)
	cd web && npm ci && npm run build

serve: ## Run the API and the built UI on http://localhost:8000 (reads .env if present)
	uv run $(if $(wildcard .env),--env-file .env) uvicorn airport_agent.api.app:app --port 8000
