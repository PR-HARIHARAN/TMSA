.PHONY: sync lint format typecheck test check run

sync:
	uv sync --locked

lint:
	uv run ruff check src tests
	uv run ruff format --check src tests

format:
	uv run ruff check --fix src tests
	uv run ruff format src tests

typecheck:
	uv run mypy src

test:
	uv run pytest

check: lint typecheck test

run:
	uv run talent-scout
