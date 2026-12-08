# syntax=docker/dockerfile:1
# Container image for the chat app: FastAPI serving the API and the built web UI.
# Build: docker build -t airport-agent .
# Run:   docker run --rm -p 8000:8000 --env-file .env airport-agent
# Secrets (OPENAI_API_KEY, ELEVENLABS_API_KEY, APP_ACCESS_CODE) are passed at run time, never baked in.

# --- Stage 1: build the web UI -------------------------------------------------------------
FROM node:22-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

# --- Stage 2: resolve Python dependencies from uv.lock -------------------------------------
FROM python:3.12-slim AS python-build
COPY --from=ghcr.io/astral-sh/uv:0.12.1 /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never
WORKDIR /app
# Dependencies first, so code changes do not invalidate this layer.
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project
COPY README.md LICENSE ./
COPY src/ src/
RUN uv sync --locked --no-dev

# --- Stage 3: runtime ----------------------------------------------------------------------
FROM python:3.12-slim AS runtime
RUN groupadd --system app && useradd --system --gid app --home-dir /app --no-create-home app
WORKDIR /app
COPY --from=python-build /app /app
COPY data/snapshot/ data/snapshot/
COPY data/reference/ data/reference/
COPY --from=web /web/dist web/dist
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    AIRPORT_AGENT_DATA_DIR=/app/data \
    AIRPORT_AGENT_CACHE_DIR=/tmp/airport-agent-cache
USER app
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=4)"]
CMD ["uvicorn", "airport_agent.api.app:app", "--host", "0.0.0.0", "--port", "8000"]
