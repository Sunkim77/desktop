# Multi-stage image. Build deps with uv, run API or worker from the same image.
FROM python:3.12-slim AS base
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1
WORKDIR /app

# Install uv.
COPY --from=ghcr.io/astral-sh/uv:0.8.17 /uv /usr/local/bin/uv

# Install dependencies first (layer cache).
COPY pyproject.toml README.md ./
COPY uv.lock* ./
RUN uv sync --no-dev --no-install-project || uv sync --no-dev

# Copy source and install the project.
COPY agent_os ./agent_os
COPY apps ./apps
COPY domains ./domains
COPY persistence ./persistence
COPY evals ./evals
COPY scripts ./scripts
COPY alembic.ini ./
RUN uv sync --no-dev

# Non-root runtime user.
RUN useradd --create-home --uid 10001 appuser && chown -R appuser /app
USER appuser

EXPOSE 8000
# Default: API. Override command for the worker.
CMD ["uv", "run", "python", "-m", "apps.api.main"]
