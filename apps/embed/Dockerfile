# Tiny CPU-only embedding service using Ollama's OpenAI-compatible
# `/v1/embeddings` endpoint. Bakes the bge-large-en-v1.5 model
# (~1.5GB) into the image so cold starts don't pull from HF.
#
# Pairs with the inference container in private-mode deployments;
# api/worker hit it via openai_compat with auth_mode="oidc_gcp".

FROM ollama/ollama:latest

# Default model. Same dim (1024) as bge-m3, so swapping models in
# the same deployment requires no DB migration — change this build
# arg, rebuild.
ARG MODEL=bge-large

# Cloud Run injects PORT (default 8080). Ollama defaults to 11434;
# OLLAMA_HOST tells it where to bind.
ENV OLLAMA_HOST=0.0.0.0:8080

# Pull the model at build time. `ollama serve` is needed in the
# background because `ollama pull` talks to a running daemon.
# `ollama` tries to bind on $OLLAMA_HOST during pull too — set a
# build-time port that won't conflict, then reset.
RUN OLLAMA_HOST=0.0.0.0:11434 ollama serve & \
    SERVE_PID=$! && \
    sleep 5 && \
    OLLAMA_HOST=0.0.0.0:11434 ollama pull "$MODEL" && \
    kill "$SERVE_PID"

EXPOSE 8080
ENTRYPOINT ["/bin/ollama"]
CMD ["serve"]
