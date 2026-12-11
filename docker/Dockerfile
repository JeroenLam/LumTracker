# syntax=docker/dockerfile:1
# Build context: repository root.   docker build -f docker/Dockerfile -t lumtracker .

# ---- Stage 1: frontend ------------------------------------------------------
# Builds the Vite app into frontend/dist once frontend/package.json exists.
# Until then an empty dist/ is produced so the image still builds.
# Runs on the build host's own architecture: the output is static files, and running node
# under QEMU emulation for the other platform crashes (SIGILL) in native build tooling.
FROM --platform=$BUILDPLATFORM node:25-alpine AS frontend
WORKDIR /build
COPY frontend/ ./
RUN if [ -f package.json ]; then \
      if [ -f package-lock.json ]; then npm ci; else npm install; fi && npm run build; \
    else \
      mkdir -p dist; \
    fi

# ---- Stage 2: python dependencies ------------------------------------------
FROM python:3.13-slim AS builder
COPY --from=ghcr.io/astral-sh/uv:0.5 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/app/.venv
WORKDIR /app/backend
# Dependencies first (cached unless the lockfile changes)
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project --no-editable
# Then the project itself (non-editable: the venv is self-contained)
COPY backend/src ./src
RUN uv sync --frozen --no-dev --no-editable

# ---- Stage 3: runtime -------------------------------------------------------
FROM python:3.13-slim AS runtime

ARG VERSION=dev
ARG REVISION=unknown
LABEL org.opencontainers.image.title="LumTracker" \
      org.opencontainers.image.description="Self-hosted anime & manga tracker" \
      org.opencontainers.image.source="https://github.com/JeroenLam/LumTracker" \
      org.opencontainers.image.licenses="MIT" \
      org.opencontainers.image.version="${VERSION}" \
      org.opencontainers.image.revision="${REVISION}"

# tzdata so the TZ env var works; default user is uid/gid 1000 (override with `user:`)
RUN apt-get update \
    && apt-get install -y --no-install-recommends tzdata \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 1000 lumtracker \
    && useradd --uid 1000 --gid 1000 --no-create-home --home-dir /tmp --shell /usr/sbin/nologin lumtracker \
    && mkdir -p /data /app/static \
    && chown lumtracker:lumtracker /data

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    HOME=/tmp \
    TZ=UTC \
    LUMTRACKER_DATA_DIR=/data \
    LUMTRACKER_STATIC_DIR=/app/static

WORKDIR /app
COPY --from=builder /app/.venv /app/.venv
COPY --from=frontend /build/dist /app/static

# Runs as non-root. Any uid:gid works (compose `user:`); /data must be writable by it.
USER 1000:1000
VOLUME ["/data"]
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD ["python", "-c", "import sys,urllib.request; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=4).status == 200 else 1)"]

CMD ["python", "-m", "lumtracker"]
