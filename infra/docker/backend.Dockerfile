# syntax=docker/dockerfile:1

FROM python:3.12.10-slim-bookworm AS base

LABEL org.opencontainers.image.title="frameforge-backend" \
      org.opencontainers.image.description="FrameForge AI FastAPI backend, ARQ worker, and isolated preview host" \
      org.opencontainers.image.source="https://github.com/bril3d/FrameForge"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

RUN --mount=type=cache,target=/var/cache/apt,sharing=locked \
    --mount=type=cache,target=/var/lib/apt,sharing=locked \
    apt-get update && apt-get upgrade -y --no-install-recommends && \
    apt-get install -y --no-install-recommends \
    libgl1 \
    libglib2.0-0 \
    libgomp1 \
    libsm6 \
    libxext6 \
    libxrender1 && \
    rm -rf /var/lib/apt/lists/*

RUN groupadd --system --gid 1001 appgroup && \
    useradd --system --uid 1001 --gid 1001 --create-home appuser && \
    mkdir -p /home/appuser/.paddlex && chown -R 1001:1001 /home/appuser/.paddlex

WORKDIR /app

FROM base AS dev

COPY --from=ghcr.io/astral-sh/uv:0.13.10 /uv /uvx /bin/

ENV UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH="/opt/venv/bin:${PATH}"

RUN mkdir -p /opt/venv && chown -R 1001:1001 /opt/venv /app

RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=services/backend/pyproject.toml,target=pyproject.toml \
    --mount=type=bind,source=services/backend/uv.lock,target=uv.lock \
    uv sync --locked --no-install-project

COPY --chown=1001:1001 templates/react-page /templates/react-page
COPY --chown=1001:1001 services/backend /app

ENV REACT_TEMPLATE_DIR=/templates/react-page

USER appuser

EXPOSE 8000

CMD ["fastapi", "dev", "app/main.py", "--host", "0.0.0.0", "--port", "8000"]

FROM base AS builder

COPY --from=ghcr.io/astral-sh/uv:0.13.10 /uv /uvx /bin/

ENV UV_PROJECT_ENVIRONMENT=/opt/venv

RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=services/backend/pyproject.toml,target=pyproject.toml \
    --mount=type=bind,source=services/backend/uv.lock,target=uv.lock \
    uv sync --locked --no-install-project --no-dev

COPY templates/react-page /templates/react-page
COPY services/backend /app

RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --no-editable

FROM base AS runtime

ENV PATH="/opt/venv/bin:${PATH}" \
    REACT_TEMPLATE_DIR=/templates/react-page

COPY --link --from=builder --chown=1001:1001 /opt/venv /opt/venv
COPY --link --from=builder --chown=1001:1001 /templates/react-page /templates/react-page
COPY --link --from=builder --chown=1001:1001 /app /app

USER appuser

EXPOSE 8000

HEALTHCHECK --interval=15s --timeout=5s --retries=5 --start-period=15s \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health', timeout=2)"]

CMD ["fastapi", "run", "app/main.py", "--host", "0.0.0.0", "--port", "8000"]
