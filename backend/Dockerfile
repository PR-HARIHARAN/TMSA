# Multi-stage production Dockerfile for Talent Market Scout Agent API
FROM ghcr.io/astral-sh/uv:0.12.4-python3.12-bookworm-slim AS builder

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

WORKDIR /app

# Install runtime dependencies first for layer caching
COPY pyproject.toml uv.lock .python-version ./
RUN uv sync --locked --no-dev --no-install-project

# Copy source and install project non-editably
COPY src/ ./src/
COPY supabase/ ./supabase/
RUN uv sync --locked --no-dev --no-editable


FROM python:3.12-slim-bookworm AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH"

WORKDIR /app

# Create non-root user
RUN groupadd --system appgroup && useradd --system --gid appgroup --create-home appuser

COPY --from=builder --chown=appuser:appgroup /app/.venv /app/.venv
COPY --from=builder --chown=appuser:appgroup /app/supabase /app/supabase

USER appuser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD python -c "import os, urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\", \"8000\")}/healthz', timeout=3)" || exit 1

# Single-worker uvicorn process (in-process EventBus requires single worker unless scaled to LISTEN/NOTIFY)
CMD ["sh", "-c", "exec uvicorn talent_scout.api.main:create_app --factory --host 0.0.0.0 --port ${PORT:-8000} --timeout-keep-alive 75"]
