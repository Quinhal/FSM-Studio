# syntax=docker/dockerfile:1
# Original targets build on a development/CI machine. The api-offline and
# web-prebuilt targets package native-built inputs on the remote Linux host;
# they never compile the frontend or build Python source distributions there.
# Override these maintained base tags with approved image digests for a release.
ARG PYTHON_IMAGE=python:3.12-slim-bookworm
ARG NODE_IMAGE=node:24-bookworm-slim
ARG NGINX_IMAGE=nginx:stable-alpine
ARG UV_IMAGE=ghcr.io/astral-sh/uv:0.12.23

FROM ${UV_IMAGE} AS uv-tool

FROM ${PYTHON_IMAGE} AS api-build
WORKDIR /app
COPY --from=uv-tool /uv /usr/local/bin/uv
ENV UV_PYTHON_DOWNLOADS=never UV_LINK_MODE=copy UV_NO_CACHE=1
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project

FROM ${PYTHON_IMAGE} AS api-runtime
WORKDIR /app
ENV PATH="/app/.venv/bin:${PATH}" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    DATABASE_PATH=/data/fsm.sqlite3 \
    COOKIE_SECURE=true
RUN groupadd --gid 10001 fsm \
    && useradd --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin fsm \
    && mkdir /data \
    && chown 10001:10001 /data
COPY --from=api-build /app/.venv /app/.venv
COPY .artifacts/release-inputs/codex/codex /usr/local/bin/codex
RUN chmod 0755 /usr/local/bin/codex
COPY backend/__init__.py ./backend/__init__.py
COPY backend/app ./backend/app
USER 10001:10001
EXPOSE 8000
HEALTHCHECK --interval=20s --timeout=5s --start-period=20s --retries=3 \
    CMD ["python", "-c", "import json,urllib.request; r=urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=3); assert r.status == 200 and json.load(r)['status'] == 'ok'"]
# The API is reachable only through the Compose network. Ignore all client
# forwarded headers; HTTPS deployments explicitly list their public origin.
CMD ["python", "-m", "uvicorn", "backend.app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--no-proxy-headers", "--timeout-keep-alive", "5", "--timeout-graceful-shutdown", "90"]

FROM ${NODE_IMAGE} AS web-build
WORKDIR /app/frontend
ARG NPM_VERSION=12.0.2
RUN npm install --global "npm@${NPM_VERSION}"
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/index.html frontend/tsconfig.json frontend/vite.config.ts ./
COPY frontend/src ./src
RUN npm run build

FROM ${NGINX_IMAGE} AS web-runtime
RUN addgroup -g 10001 fsm \
    && adduser -D -H -u 10001 -G fsm fsm \
    && rm -rf /usr/share/nginx/html/* \
    && command -v wget
COPY deploy/nginx.conf /etc/nginx/nginx.conf
COPY --from=web-build /app/.artifacts/frontend/ /usr/share/nginx/html/
USER 10001:10001
RUN nginx -t
EXPOSE 8080
HEALTHCHECK --interval=20s --timeout=5s --start-period=10s --retries=3 \
    CMD ["wget", "-q", "-O", "/dev/null", "http://127.0.0.1:8080/healthz"]
# Skip the upstream image's entrypoint scripts: the filesystem is read-only.
ENTRYPOINT ["nginx"]
CMD ["-g", "daemon off;"]

# Low-memory remote packaging route. Prepare these inputs with
# scripts/Prepare-RemoteRelease.ps1; no local Docker daemon is required.
FROM ${PYTHON_IMAGE} AS api-offline-build
WORKDIR /app
COPY .artifacts/release-inputs/requirements.txt /inputs/requirements.txt
COPY .artifacts/release-inputs/wheels/ /inputs/wheels/
RUN python -m venv /app/.venv \
    && /app/.venv/bin/python -m pip install --no-index --no-cache-dir \
       --no-compile --only-binary=:all: --require-hashes \
       --find-links=/inputs/wheels -r /inputs/requirements.txt \
    && /app/.venv/bin/python -m pip check

FROM ${PYTHON_IMAGE} AS api-offline
WORKDIR /app
ENV PATH="/app/.venv/bin:${PATH}" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    DATABASE_PATH=/data/fsm.sqlite3 \
    COOKIE_SECURE=true
RUN groupadd --gid 10001 fsm \
    && useradd --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin fsm \
    && mkdir /data \
    && chown 10001:10001 /data
COPY --from=api-offline-build /app/.venv /app/.venv
COPY .artifacts/release-inputs/codex/codex /usr/local/bin/codex
RUN chmod 0755 /usr/local/bin/codex
COPY backend/__init__.py ./backend/__init__.py
COPY backend/app ./backend/app
USER 10001:10001
EXPOSE 8000
HEALTHCHECK --interval=20s --timeout=5s --start-period=20s --retries=3 \
    CMD ["python", "-c", "import json,urllib.request; r=urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=3); assert r.status == 200 and json.load(r)['status'] == 'ok'"]
CMD ["python", "-m", "uvicorn", "backend.app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--no-proxy-headers", "--timeout-keep-alive", "5", "--timeout-graceful-shutdown", "90"]

FROM ${NGINX_IMAGE} AS web-prebuilt
RUN addgroup -g 10001 fsm \
    && adduser -D -H -u 10001 -G fsm fsm \
    && rm -rf /usr/share/nginx/html/* \
    && command -v wget
COPY deploy/nginx.conf /etc/nginx/nginx.conf
COPY .artifacts/release-inputs/web/ /usr/share/nginx/html/
USER 10001:10001
RUN nginx -t
EXPOSE 8080
HEALTHCHECK --interval=20s --timeout=5s --start-period=10s --retries=3 \
    CMD ["wget", "-q", "-O", "/dev/null", "http://127.0.0.1:8080/healthz"]
ENTRYPOINT ["nginx"]
CMD ["-g", "daemon off;"]
