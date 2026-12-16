.PHONY: install dev-api dev-web test lint db-test

install:
	pnpm install
	cd apps/api && uv sync

dev-api:
	cd apps/api && uv run uvicorn app.main:app --reload

dev-web:
	pnpm dev:web

lint:
	pnpm lint && pnpm typecheck
	cd apps/api && uv run ruff check . && uv run ruff format --check . && uv run mypy app

test: db-test
	cd apps/api && uv run pytest -q

db-test:
	scripts/db-test.sh
