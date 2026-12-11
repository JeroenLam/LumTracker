.PHONY: help install lint format typecheck test check
help:  ## Show targets
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-12s %s\n", $$1, $$2}'
install:  ## Install backend dependencies
	cd backend && uv sync
lint:  ## Ruff lint + format check
	cd backend && uv run ruff check . && uv run ruff format --check .
format:  ## Auto-format
	cd backend && uv run ruff check --fix . && uv run ruff format .
typecheck:  ## mypy (strict)
	cd backend && uv run mypy
test:  ## Run tests with coverage
	cd backend && uv run pytest --cov
check: lint typecheck test  ## Everything CI runs
