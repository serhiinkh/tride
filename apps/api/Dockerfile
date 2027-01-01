# syntax=docker/dockerfile:1
# Docling (and its system deps) were moved to apps/parse. This image only
# needs build-essential for C-extension packages (psycopg, cryptography).
FROM python:3.12-slim AS base

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1

RUN apt-get update && apt-get install -y --no-install-recommends \
        build-essential \
    && rm -rf /var/lib/apt/lists/*

RUN pip install uv

WORKDIR /workspace

COPY pyproject.toml uv.lock ./
COPY python-packages/engine/pyproject.toml python-packages/engine/README.md python-packages/engine/
COPY apps/api/pyproject.toml apps/api/
COPY apps/worker/pyproject.toml apps/worker/

RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --package api --package worker --no-install-workspace --frozen

COPY python-packages/engine/src python-packages/engine/src
COPY python-packages/engine/alembic.ini python-packages/engine/
COPY python-packages/engine/alembic python-packages/engine/alembic
COPY apps/api/src apps/api/src
# Outside of Google Cloud the worker is its own process. It runs from this image too.
COPY apps/worker/src apps/worker/src

RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --package api --package worker --frozen

# uv compiles the libraries only. Without this, Python would compile Tride's own code again
# at every start.
RUN /workspace/.venv/bin/python -m compileall -q --invalidation-mode unchecked-hash \
    python-packages/engine/src apps/api/src apps/worker/src

# The commit that the code comes from, for the System page. Late, so that the layers above stay
# in the cache.
ARG TRIDE_COMMIT=""
ENV TRIDE_COMMIT=$TRIDE_COMMIT

EXPOSE 8080

# Call the venv's uvicorn directly. `uv run` would re-check the workspace
# at every container start, which on Cloud Run cold-starts adds 30-60s of
# "Building api / Built api" before uvicorn even comes up.
CMD ["/workspace/.venv/bin/uvicorn", "api.main:app", "--host", "0.0.0.0", "--port", "8080"]
