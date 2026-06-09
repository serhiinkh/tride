# vLLM serving Qwen2.5 72B Instruct AWQ for the private-mode
# Cloud Run inference service.
#
# Model weights are NOT baked into the image — they live in a GCS bucket
# (see infra/terraform/environments/dev/main.tf: module "models_bucket")
# and are downloaded by entrypoint.sh at container startup via
# `gcloud storage cp` over Direct VPC + Private Google Access.
#
# Trade vs the previous "bake weights" approach:
#   - Image build: 45-90 min -> ~5 min (no HF download layer)
#   - Image size:  ~40 GB     -> ~10 GB (vLLM + gcloud SDK only)
#   - Cold start:  60-90 s    -> ~90-130 s (adds ~20-40s GCS download)
# Cold start is slightly worse, but build/deploy iteration is far
# faster. For 72B models you almost always want min_instances >= 1
# anyway.

FROM vllm/vllm-openai:latest

# Install gcloud CLI so the entrypoint can pull weights from GCS using
# the Cloud Run instance's service-account credentials via the metadata
# server. ~150 MB on top of the vLLM base image.
RUN apt-get update && apt-get install -y --no-install-recommends \
        curl ca-certificates gnupg && \
    curl -fsSL https://packages.cloud.google.com/apt/doc/apt-key.gpg \
        | gpg --dearmor -o /usr/share/keyrings/cloud.google.gpg && \
    echo "deb [signed-by=/usr/share/keyrings/cloud.google.gpg] https://packages.cloud.google.com/apt cloud-sdk main" \
        > /etc/apt/sources.list.d/google-cloud-sdk.list && \
    apt-get update && apt-get install -y --no-install-recommends google-cloud-cli && \
    apt-get clean && rm -rf /var/lib/apt/lists/*

# vLLM reads weights from a local directory. /models is created
# world-writable so the vllm-openai non-root user can read what
# entrypoint.sh writes there.
ENV HF_HOME=/models
RUN mkdir -p /models/llm && chmod -R 0777 /models

COPY entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh

ENV VLLM_PORT=8080

# Override the vllm-openai base entrypoint; entrypoint.sh handles the
# full lifecycle (GCS download -> exec vllm serve).
ENTRYPOINT ["/entrypoint.sh"]
