# syntax=docker/dockerfile:1
FROM python:3.12-slim AS base

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1

RUN apt-get update && apt-get install -y --no-install-recommends \
        build-essential \
        libgl1 \
        libglib2.0-0 \
        poppler-utils \
        tesseract-ocr \
    && rm -rf /var/lib/apt/lists/*

RUN pip install uv

WORKDIR /workspace

COPY pyproject.toml uv.lock ./
COPY python-packages/engine/pyproject.toml python-packages/engine/README.md python-packages/engine/
COPY apps/api/pyproject.toml apps/api/
COPY apps/worker/pyproject.toml apps/worker/

RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --package api --no-install-project --frozen

COPY python-packages/engine/src python-packages/engine/src
COPY python-packages/engine/alembic.ini python-packages/engine/
COPY python-packages/engine/alembic python-packages/engine/alembic
COPY apps/api/src apps/api/src

RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --package api --frozen

COPY scripts/warm_docling.py /tmp/warm_docling.py
RUN --mount=type=cache,target=/root/.cache/uv \
    uv run --package api python /tmp/warm_docling.py

EXPOSE 8080

# Call the venv's uvicorn directly. `uv run` would re-check the workspace
# at every container start, which on Cloud Run cold-starts adds 30-60s of
# "Building api / Built api" before uvicorn even comes up.
CMD ["/workspace/.venv/bin/uvicorn", "api.main:app", "--host", "0.0.0.0", "--port", "8080"]
