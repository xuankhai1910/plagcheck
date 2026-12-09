# syntax=docker/dockerfile:1.7
# Targets:
#   runtime - api / worker / beat image (no dev dependencies)
#   dev     - tests and eval scripts that need poppler or WeasyPrint (make test-docker, make spike)

FROM python:3.12-slim-trixie AS base

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUTF8=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH=/opt/venv/bin:$PATH \
    IN_PLAGCHECK_IMAGE=1

# poppler-utils: pdftotext fallback extractor (run as a binary).
# fonts-noto-*: Vietnamese glyphs for report.pdf. pango/harfbuzz: WeasyPrint runtime (M5).
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
        poppler-utils \
        fontconfig fonts-noto-core fonts-noto-mono \
        libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz-subset0 \
 && rm -rf /var/lib/apt/lists/*

COPY --from=ghcr.io/astral-sh/uv:0.13.12 /uv /uvx /bin/

RUN useradd --create-home --uid 10001 app \
 && mkdir -p /var/lib/plagcheck \
 && chown app:app /var/lib/plagcheck
# /var/lib/plagcheck: the storage volume (uploads, results, index cache); a new named volume
# copies this ownership, so the non-root app user can write it.
WORKDIR /app


FROM base AS runtime
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev --no-install-project
COPY src ./src
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev --no-editable
# Migrations run from the runtime image (make up: alembic upgrade head).
COPY alembic.ini ./
COPY migrations ./migrations
USER app


FROM base AS dev
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-install-project
# Editable install: the repo is bind-mounted over /app at run time (docker-compose `tools`).
COPY src ./src
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen
USER app
