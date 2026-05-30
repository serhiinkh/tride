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
    uv sync --package worker --no-install-project --frozen

COPY python-packages/engine/src python-packages/engine/src
COPY apps/worker/src apps/worker/src

RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --package worker --frozen

COPY scripts/warm_docling.py /tmp/warm_docling.py
RUN --mount=type=cache,target=/root/.cache/uv \
    uv run --package worker python /tmp/warm_docling.py

# Same reasoning as api/Dockerfile: bypass `uv run` so the container
# doesn't re-sync the workspace on every cold start.
CMD ["/workspace/.venv/bin/python", "-m", "worker.main"]
