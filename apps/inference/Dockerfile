# vLLM serving Llama 3.3 70B Instruct (AWQ INT4) for the private-mode
# Cloud Run inference service.
#
# Image is huge (~40GB) because we bake the model weights at build time.
# Trade: longer Cloud Build (60-90 min initial) for predictable cold
# starts (60-90s, just VRAM load — no weight download). After the first
# Cloud Build the layers are cached, subsequent builds are fast unless
# the model arg changes.
#
# Default model: hugging-quants/Llama-3.3-70B-Instruct-AWQ-INT4 (~35GB
# on disk, ~50GB in VRAM). NOT gated — no HF_TOKEN needed for default
# build. To use the official meta-llama gated repo, override MODEL_REPO
# and pass HF_TOKEN as a build secret.

FROM vllm/vllm-openai:latest

# Tunable at build time.
ARG MODEL_REPO=hugging-quants/Llama-3.3-70B-Instruct-AWQ-INT4
ARG HF_TOKEN=

# Where vLLM expects the cached model. Pre-creating + chowning avoids
# permission issues when vllm-openai's non-root user reads it.
ENV HF_HOME=/models
RUN mkdir -p /models && chmod 0777 /models

# Pull the model into the image. `huggingface-cli download` is shipped
# in the vLLM image; uses HF_TOKEN if set (gated repos), anonymous
# otherwise. Pinning revision=main is the easiest stable strategy;
# bump as needed.
RUN --mount=type=secret,id=hf_token,target=/run/secrets/hf_token,required=false \
    if [ -f /run/secrets/hf_token ]; then \
        export HF_TOKEN="$(cat /run/secrets/hf_token)"; \
    fi && \
    huggingface-cli download "$MODEL_REPO" \
        --local-dir /models/llm \
        --local-dir-use-symlinks False \
        --quiet

# Cloud Run injects PORT (default 8080). vLLM's OpenAI-compatible
# server listens here. `--gpu-memory-utilization 0.85` leaves headroom
# for KV cache + spikes; tune up if instances stay below.
ENV MODEL_PATH=/models/llm
ENV VLLM_PORT=8080

# Single CMD because vLLM's entrypoint takes args directly. Cloud Run
# probes /health which vLLM exposes natively.
CMD vllm serve "$MODEL_PATH" \
    --host 0.0.0.0 \
    --port "${PORT:-$VLLM_PORT}" \
    --gpu-memory-utilization 0.85 \
    --max-model-len 16384 \
    --quantization awq \
    --served-model-name llama-3.3-70b-instruct
