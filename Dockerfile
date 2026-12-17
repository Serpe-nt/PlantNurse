# syntax=docker/dockerfile:1
# PlantNurse: one image, one process (polling + scheduler + web). No secrets are baked in:
# configuration comes from .env at run time (compose env_file).

# 1. Mini App: Node builds webapp/dist; Node is not in the final image.
FROM node:24-slim@sha256:115c0283a4266dd3efe6c0cd3841738842d8fd66fb8b4fd2eebbaee2ff7d27b8 AS web
WORKDIR /build/webapp
COPY webapp/package.json webapp/package-lock.json ./
RUN npm ci --ignore-scripts --no-audit --no-fund
COPY webapp/ ./
RUN npm run build

# 2. Python dependencies from uv.lock, no development groups.
FROM python:3.13-slim@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7 AS venv
COPY --from=ghcr.io/astral-sh/uv:0.13.12@sha256:9a080616fc96583cc7014041433121eec66b0e00d255a25b4d9ba81397716fbb /uv /usr/local/bin/uv
ENV UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1 \
    UV_PYTHON_DOWNLOADS=never
WORKDIR /build
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

# 3. Runtime: no Node, no compilers, no uv. Fixed non-root user (UID 10001).
FROM python:3.13-slim@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7 AS runtime
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONPATH=/srv/plantnurse/src \
    PATH=/opt/venv/bin:$PATH \
    DATA_DIR=/data \
    MPLCONFIGDIR=/tmp/matplotlib
# Debian security fixes published after the base image was built; pip is never used at run time
# (the app runs from /opt/venv), so it and its vendored libraries are removed.
RUN apt-get update \
 && apt-get -y upgrade --no-install-recommends \
 && rm -rf /var/lib/apt/lists/* \
 && python -m pip uninstall --yes --no-input pip \
 && groupadd --gid 10001 plantnurse \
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
