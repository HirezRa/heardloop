# One image for both services: api (default CMD) and worker (compose overrides the command).
# Build context is the repository root (see docker-compose.yml) so VERSION can be copied in.
FROM python:3.15-slim@sha256:08a4c22c92b79ec821a7ad49768480039ee5b7accac3955228e75366e30abc8e AS runtime

COPY --from=ghcr.io/astral-sh/uv:0.12.21 /uv /usr/local/bin/uv

ARG VERSION=0.0.0
ARG GIT_SHA=unknown
LABEL org.opencontainers.image.version=${VERSION} \
      org.opencontainers.image.revision=${GIT_SHA}
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    # Prefer the image's Python so the venv does not point at a root-only download under /root.
    UV_PYTHON_PREFERENCE=only-system \
    PATH="/usr/lib/postgresql/17/bin:/opt/venv/bin:$PATH" \
    HEARDLOOP_GIT_SHA=${GIT_SHA}

WORKDIR /app
COPY src/backend/pyproject.toml src/backend/uv.lock ./
RUN uv sync --frozen --no-dev

# PostgreSQL 17 client (must match the db service major version) for on-demand full backups.
# python:3.14-slim is Debian trixie; postgresql-client-17 is in the default apt suite there.
# Use the absolute binary (not pg_wrapper on PATH) for the version check.
USER root
RUN apt-get update \
    && apt-get install -y --no-install-recommends postgresql-client-17 \
    && /usr/lib/postgresql/17/bin/pg_dump --version | grep -E 'PostgreSQL\) 17\.' \
    && rm -rf /var/lib/apt/lists/*

COPY VERSION ./VERSION
COPY src/backend/alembic.ini ./
COPY src/backend/migrations/ migrations/
COPY src/backend/heardloop/ heardloop/

RUN groupadd --gid 10070 hlbackup \
    && useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin --gid hlbackup app \
    && usermod -aG hlbackup app \
    && mkdir -p /data/media /data/staging \
    && chown app /data/media \
    && chmod 1777 /data/staging
USER app

EXPOSE 8000
# X-Forwarded-* headers are trusted only from the Docker network range (the web/nginx container, which
# overwrites X-Forwarded-For with the real client address) and from localhost (health check).
# Compose default networks use 172.16.0.0/12; widen it only if the stack runs on a custom network.
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn heardloop.api.main:app --host 0.0.0.0 --port 8000 --no-server-header --proxy-headers --forwarded-allow-ips=172.16.0.0/12,127.0.0.1"]
