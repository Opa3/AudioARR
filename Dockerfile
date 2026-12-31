# One image: FastAPI backend, built web UI and ffmpeg/ffprobe.
#
# Targets:
#   check    lint, type check and tests for backend and frontend, example compose (used by CI,
#            produces no image)
#   runtime  the application image (default)

# Registry for the official base images. Override to use a mirror, for example
#   --build-arg BASE_REGISTRY=public.ecr.aws/docker/library
ARG BASE_REGISTRY=docker.io/library
ARG PYTHON_VERSION=3.13
ARG NODE_VERSION=22
ARG UV_VERSION=0.11.32
ARG DOCKER_CLI_VERSION=29

# ---------------------------------------------------------------------------- frontend
FROM ${BASE_REGISTRY}/node:${NODE_VERSION}-bookworm-slim AS frontend-deps
ENV CI=true \
    PNPM_HOME=/pnpm \
    COREPACK_ENABLE_DOWNLOAD_PROMPT=0
RUN corepack enable
WORKDIR /app/frontend
COPY frontend/package.json frontend/pnpm-lock.yaml frontend/pnpm-workspace.yaml ./
RUN --mount=type=cache,id=audioarr-pnpm,target=/pnpm/store \
    pnpm install --frozen-lockfile
COPY frontend/ ./

FROM frontend-deps AS frontend-check
# src/lib/palettes.spec.ts holds the colour themes of the UI equal to the list the account accepts.
COPY backend/src/audioarr/core/users.py /app/backend/src/audioarr/core/users.py
RUN pnpm lint && pnpm check && pnpm test && touch /frontend-ok

FROM frontend-deps AS frontend-build
RUN pnpm build

# ----------------------------------------------------------------------------- backend
FROM ${BASE_REGISTRY}/python:${PYTHON_VERSION}-slim-bookworm AS backend-base
ARG UV_VERSION
RUN pip install --no-cache-dir --disable-pip-version-check "uv==${UV_VERSION}"
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=0 \
    UV_PROJECT_ENVIRONMENT=/opt/venv
WORKDIR /app/backend

FROM backend-base AS backend-check
# The import tests run the real ffprobe against a generated audio corpus (pytest -m audio).
# AUDIOARR_REQUIRE_FFMPEG turns a missing ffmpeg into a failure instead of skipped tests.
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*
ENV AUDIOARR_REQUIRE_FFMPEG=1
RUN --mount=type=cache,id=audioarr-uv,target=/root/.cache/uv \
    --mount=type=bind,source=backend/pyproject.toml,target=pyproject.toml \
    --mount=type=bind,source=backend/uv.lock,target=uv.lock \
    uv sync --locked --no-install-project
COPY backend/ ./
# tests/test_history_labels.py: every history event the backend writes has a name in the web UI.
COPY frontend/src/lib/wishes/labels.ts /app/frontend/src/lib/wishes/labels.ts
# tests/test_job_labels.py: the same for every background job.
COPY frontend/src/lib/system/labels.ts /app/frontend/src/lib/system/labels.ts
RUN --mount=type=cache,id=audioarr-uv,target=/root/.cache/uv \
    uv sync --locked
RUN uv run --no-sync ruff format --check . \
    && uv run --no-sync ruff check . \
    && uv run --no-sync mypy \
    && uv run --no-sync pytest \
    && touch /backend-ok

FROM backend-base AS backend-build
RUN --mount=type=cache,id=audioarr-uv,target=/root/.cache/uv \
    --mount=type=bind,source=backend/pyproject.toml,target=pyproject.toml \
    --mount=type=bind,source=backend/uv.lock,target=uv.lock \
    uv sync --locked --no-dev --no-install-project
COPY backend/ ./
# The built UI ships inside the Python package and is served by the backend.
COPY --from=frontend-build /app/frontend/build ./src/audioarr/static
RUN --mount=type=cache,id=audioarr-uv,target=/root/.cache/uv \
    uv sync --locked --no-dev --no-editable

# ------------------------------------------------------------------------ compose files
# The example compose must stay valid with every profile on (docs/installation.md). Only the
# file is read, no daemon is needed.
FROM ${BASE_REGISTRY}/docker:${DOCKER_CLI_VERSION}-cli AS compose-check
WORKDIR /compose
COPY docker/compose.example.yaml docker/env.example ./
RUN COMPOSE_PROFILES=searxng,audiobookshelf,prowlarr,qbittorrent,sabnzbd \
    docker compose --file compose.example.yaml --env-file env.example config --quiet \
    && touch /compose-ok

# ------------------------------------------------------------------------------- check
FROM scratch AS check
COPY --from=backend-check /backend-ok /backend-ok
COPY --from=frontend-check /frontend-ok /frontend-ok
COPY --from=compose-check /compose-ok /compose-ok

# ----------------------------------------------------------------------------- runtime
FROM ${BASE_REGISTRY}/python:${PYTHON_VERSION}-slim-bookworm AS runtime
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*
COPY --from=backend-build /opt/venv /opt/venv
COPY docker/entrypoint.sh /usr/local/bin/entrypoint.sh

ENV PATH="/opt/venv/bin:${PATH}" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    AUDIOARR_CONFIG_DIR=/config \
    AUDIOARR_PORT=8585 \
    PUID=1000 \
    PGID=1000

VOLUME ["/config"]
EXPOSE 8585
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD ["python", "-m", "audioarr.healthcheck"]

ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
CMD ["audioarr"]
