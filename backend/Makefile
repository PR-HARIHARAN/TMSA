.PHONY: sync lint format typecheck test check run api migrate cleanup-events events-doc load-test

sync:
	uv sync --locked

lint:
	uv run ruff check src tests scripts
	uv run ruff format --check src tests scripts

format:
	uv run ruff check --fix src tests scripts
	uv run ruff format src tests scripts

typecheck:
	uv run mypy src tests scripts

test:
	uv run pytest

check: lint typecheck test

run:
	uv run talent-scout

api:
	uv run uvicorn talent_scout.api.main:create_app --factory --host 0.0.0.0 --port 8000 --loop asyncio:SelectorEventLoop --timeout-keep-alive 75

migrate:
	uv run python scripts/apply_migrations.py

cleanup-events:
	uv run python scripts/cleanup_events.py

events-doc:
	uv run python scripts/generate_events_doc.py

load-test:
	uv run python scripts/load_test_sse.py --concurrency 50
