#!/usr/bin/env bash
# Cloud Run inference entrypoint. Downloads model weights from GCS into
# /models/llm on first start, then execs vLLM. Skips the download on
# warm container restarts (the local dir survives across requests on
# the same instance).
#
# Required env: MODEL_GCS_URI (e.g. gs://tride-497822-dev-models/qwen2.5-72b-awq)
# Optional env: SERVED_MODEL_NAME, VLLM_PORT, GPU_MEMORY_UTILIZATION,
#               MAX_MODEL_LEN, QUANTIZATION
set -euo pipefail

if [ -z "${MODEL_GCS_URI:-}" ]; then
    echo "[entrypoint] FATAL: MODEL_GCS_URI is not set" >&2
    exit 1
fi

MODEL_DIR=/models/llm
SENTINEL="$MODEL_DIR/.download_complete"

if [ ! -f "$SENTINEL" ]; then
    echo "[entrypoint] Downloading weights from $MODEL_GCS_URI -> $MODEL_DIR"
    start=$(date +%s)
    # gcloud storage cp parallelizes by default and picks up the Cloud
    # Run instance's service-account credentials via metadata server.
    gcloud storage cp --recursive "${MODEL_GCS_URI%/}/*" "$MODEL_DIR/"
    touch "$SENTINEL"
    echo "[entrypoint] Download done in $(( $(date +%s) - start ))s"
else
    echo "[entrypoint] Weights cache hit at $MODEL_DIR"
fi

exec vllm serve "$MODEL_DIR" \
    --host 0.0.0.0 \
    --port "${VLLM_PORT:-8080}" \
    --gpu-memory-utilization "${GPU_MEMORY_UTILIZATION:-0.85}" \
    --max-model-len "${MAX_MODEL_LEN:-16384}" \
    --quantization "${QUANTIZATION:-awq_marlin}" \
    --served-model-name "${SERVED_MODEL_NAME:-qwen2.5-72b-instruct-awq}"
