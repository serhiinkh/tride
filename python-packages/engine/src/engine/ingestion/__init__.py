"""Ingestion parsing, chunking, and task handlers.

Task registration is explicit in worker/API entrypoints so parse-only imports
can use `docling_pipeline` without pulling in database and queue dependencies.
"""
