# syntax=docker/dockerfile:1
# PlantNurse: one image, one process (polling + scheduler + web). No secrets are baked in:
# configuration comes from .env at run time (compose env_file).

# 1. Mini App: Node builds webapp/dist; Node is not in the final image.
FROM node:24-slim AS web
WORKDIR /build/webapp
COPY webapp/package.json webapp/package-lock.json ./
RUN npm ci
COPY webapp/ ./
RUN npm run build

# 2. Python dependencies from uv.lock, no development groups.
FROM python:3.13-slim AS venv
COPY --from=ghcr.io/astral-sh/uv:0.13.12 /uv /usr/local/bin/uv
ENV UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1 \
    UV_PYTHON_DOWNLOADS=never
WORKDIR /build
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

# 3. Runtime: no Node, no compilers, no uv. Fixed non-root user (UID 10001).
FROM python:3.13-slim AS runtime
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONPATH=/srv/plantnurse/src \
    PATH=/opt/venv/bin:$PATH \
    DATA_DIR=/data \
    MPLCONFIGDIR=/tmp/matplotlib
RUN groupadd --gid 10001 plantnurse \
 && useradd --uid 10001 --gid 10001 --no-create-home --home-dir /nonexistent \
            --shell /usr/sbin/nologin plantnurse \
 && mkdir /data \
 && chown 10001:10001 /data
COPY --from=venv /opt/venv /opt/venv
WORKDIR /srv/plantnurse
COPY src ./src
# Only the scripts the runbook runs inside the container; the live and evaluation scripts call the network.
COPY scripts/backup.py scripts/restore.py scripts/doctor.py scripts/set_bot_profile.py ./scripts/
COPY alembic.ini ./
COPY --from=web /build/webapp/dist ./webapp/dist
USER 10001:10001
EXPOSE 8080
VOLUME ["/data"]
CMD ["python", "-m", "plantnurse"]
