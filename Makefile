.PHONY: help install lint format typecheck test check migration openapi frontend-install frontend-check dev-frontend
help:  ## Show targets
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-12s %s\n", $$1, $$2}'
install:  ## Install backend dependencies
	cd backend && uv sync
lint:  ## Ruff lint + format check
	cd backend && uv run ruff check . ../docs/examples && uv run ruff format --check . ../docs/examples
format:  ## Auto-format
	cd backend && uv run ruff check --fix . ../docs/examples && uv run ruff format . ../docs/examples
typecheck:  ## mypy (strict)
	cd backend && uv run mypy && uv run mypy ../docs/examples/jellyfin_tutorial.py
test:  ## Run tests with coverage
	cd backend && uv run pytest --cov
migration:  ## Autogenerate a migration: make migration m="add foo table"
	cd backend && uv run python -m lumtracker.migrate_cli "$(m)"
check: lint typecheck test  ## Everything CI runs
openapi:  ## Regenerate frontend/openapi.json and the typed API client
	cd backend && uv run python -m lumtracker.export_openapi ../frontend/openapi.json
	cd frontend && npm run api
frontend-install:  ## Install frontend dependencies
	cd frontend && npm ci
frontend-check:  ## Frontend lint, typecheck, tests and build
	cd frontend && npm run lint && npm run typecheck && npm test && npm run build
dev-frontend:  ## Vite dev server (proxies /api to http://localhost:8000)
	cd frontend && npm run dev
