.DEFAULT_GOAL := help
UV ?= uv

.PHONY: help install format lint typecheck test test-unit test-integration test-contract test-resilience test-e2e eval up down migrate seed smoke run-api run-worker clean

help: ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | awk 'BEGIN{FS=":.*?## "}{printf "  \033[36m%-18s\033[0m %s\n", $$1, $$2}'

install: ## Install dependencies (uv sync)
	$(UV) sync --extra dev

format: ## Format code
	$(UV) run ruff format .

lint: ## Lint code
	$(UV) run ruff check .

typecheck: ## Type-check
	$(UV) run mypy

test: ## Run the full test suite (SQLite + mock provider)
	$(UV) run pytest

test-unit: ## Unit tests
	$(UV) run pytest tests/unit

test-integration: ## Integration tests
	$(UV) run pytest tests/integration

test-contract: ## Contract tests
	$(UV) run pytest tests/contract

test-resilience: ## Resilience tests
	$(UV) run pytest tests/resilience

test-e2e: ## End-to-end tests
	$(UV) run pytest tests/e2e

eval: ## Run the evaluation harness
	$(UV) run python -m evals.run

up: ## Start local infra (Docker Compose)
	docker compose up -d --build

down: ## Stop local infra
	docker compose down -v

migrate: ## Apply database migrations
	$(UV) run alembic upgrade head

seed: ## Seed demo data
	$(UV) run python -m scripts.seed

smoke: ## Run the smoke test against the real runtime
	$(UV) run python -m scripts.smoke

run-api: ## Start the API
	$(UV) run python -m apps.api.main

run-worker: ## Start the worker
	$(UV) run python -m apps.worker.main

clean: ## Remove local artifacts and db
	rm -f agentos.db && rm -rf _artifacts .pytest_cache .mypy_cache .ruff_cache
