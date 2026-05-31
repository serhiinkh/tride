# syntax=docker/dockerfile:1
# Docling parse service. Bakes model weights (~2.2 GB) into the image so
# Cloud Run cold starts don't need HuggingFace egress. api + worker images
# are kept slim by delegating all parsing here.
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
COPY apps/parse/pyproject.toml apps/parse/

RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --package parse --no-install-project --frozen

COPY python-packages/engine/src python-packages/engine/src
COPY apps/parse/src apps/parse/src

RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --package parse --frozen

# Bake Docling model weights into this layer. Eliminates HuggingFace pulls
# on cold starts. api/worker Dockerfiles no longer run this step.
COPY scripts/warm_docling.py /tmp/warm_docling.py
RUN --mount=type=cache,target=/root/.cache/uv \
    uv run --package parse python /tmp/warm_docling.py

EXPOSE 8080

CMD ["/workspace/.venv/bin/uvicorn", "parse.main:app", "--host", "0.0.0.0", "--port", "8080"]
