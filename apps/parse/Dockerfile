# syntax=docker/dockerfile:1
# Docling parse service. Bakes model weights (~2.2 GB) into the image so
# Cloud Run cold starts don't need HuggingFace egress. api + worker images
# are kept slim by delegating all parsing here.
FROM python:3.12-slim AS base

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1 \
    HF_HOME=/workspace/.cache/huggingface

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

# Bake Docling model weights into this layer. Models go to /workspace/.cache
# (pinned by HF_HOME above) so the same path is found at runtime. Only the
# uv package cache is mount-cached (speeds up rebuilds without hiding model
# files from the image layer).
COPY scripts/warm_docling.py /tmp/warm_docling.py
RUN --mount=type=cache,target=/root/.cache/uv \
    uv run --package parse python /tmp/warm_docling.py

# Models are baked above. Tell HF hub to skip all online revision checks at
# runtime — no network round-trips, no 429s, straight to the cached weights.
ENV HF_HUB_OFFLINE=1

EXPOSE 8080

CMD ["/workspace/.venv/bin/uvicorn", "parse.main:app", "--host", "0.0.0.0", "--port", "8080"]
