# syntax=docker/dockerfile:1.7
FROM ghcr.io/astral-sh/uv:0.13.13 AS uv

FROM python:3.13.18-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    PATH=/opt/venv/bin:$PATH
RUN apt-get update \
    && apt-get upgrade --yes --no-install-recommends \
    && rm -rf /var/lib/apt/lists/*
RUN groupadd --system --gid 10001 framevory \
    && useradd --system --uid 10001 --gid framevory --home-dir /app --shell /usr/sbin/nologin framevory
WORKDIR /app

FROM base AS deps
COPY pyproject.toml uv.lock ./
COPY packages/backend/pyproject.toml packages/backend/pyproject.toml
COPY apps/api/pyproject.toml apps/api/pyproject.toml
COPY apps/worker/pyproject.toml apps/worker/pyproject.toml
RUN --mount=from=uv,source=/uv,target=/usr/local/bin/uv \
    --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev --no-install-workspace

FROM deps AS dev
COPY --from=uv /uv /usr/local/bin/uv
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-install-workspace
COPY . .
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen

FROM deps AS runtime
COPY packages packages
COPY apps/api apps/api
COPY apps/worker apps/worker
RUN install -d -m 0755 /usr/share/doc/framevory
COPY --chmod=0644 LICENSE /usr/share/doc/framevory/LICENSE
COPY --chmod=0644 third_party/notices/backend.txt /usr/share/doc/framevory/third-party-notices.txt
RUN --mount=from=uv,source=/uv,target=/usr/local/bin/uv \
    --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev --no-editable \
    && rm -rf packages apps \
    && install -d -o framevory -g framevory -m 0700 /var/tmp/framevory
ARG FRAMEVORY_SOURCE_URL=""
ENV FRAMEVORY_SOURCE_URL=$FRAMEVORY_SOURCE_URL
USER framevory
EXPOSE 8000
CMD ["uvicorn", "framevory_api.app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]
