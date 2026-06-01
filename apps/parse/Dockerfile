# syntax=docker/dockerfile:1
# Tride parse service wrapper. The official Docling Serve CPU image already
# carries Docling, its system dependencies, and model artifacts; this image only
# layers Tride's storage-aware /parse API on top.
FROM quay.io/docling-project/docling-serve-cpu@sha256:300c0210c4bb09b81355cd2d270732abf6e16b07e1e2dd9cb3bea97cd3d18cf3

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONPATH=/opt/app-root/src/python-packages/engine/src:/opt/app-root/src/apps/parse/src

EXPOSE 8080

COPY --chown=1001:0 python-packages/engine/src python-packages/engine/src
COPY --chown=1001:0 apps/parse/src apps/parse/src

COPY --chown=1001:0 scripts/warm_parse_models.py /tmp/warm_parse_models.py
RUN python /tmp/warm_parse_models.py

ENV HF_HUB_OFFLINE=1 \
    TRANSFORMERS_OFFLINE=1 \
    HF_DATASETS_OFFLINE=1

CMD ["python", "-m", "uvicorn", "parse.main:app", "--host", "0.0.0.0", "--port", "8080"]
