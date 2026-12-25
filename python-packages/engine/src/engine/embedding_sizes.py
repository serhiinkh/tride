"""Vector sizes of embedding models, used to choose the size on a fresh install."""

# Models that always return this size.
KNOWN_EMBEDDING_DIMS: dict[str, int] = {
    # OpenAI Inc.
    "text-embedding-3-small": 1536,
    "text-embedding-3-large": 3072,
    "text-embedding-ada-002": 1536,
    # Ollama / OSS commonly served
    "nomic-embed-text": 768,
    "mxbai-embed-large": 1024,
    "bge-base-en-v1.5": 768,
    "bge-large": 1024,
    "bge-large-en-v1.5": 1024,
    "bge-m3": 1024,
    "all-minilm": 384,
    "all-mpnet-base-v2": 768,
    "multilingual-e5-large": 1024,
}

# Gemini models return the size we ask for. This is Tride's choice for new installs.
GEMINI_EMBEDDING_DIM = 768


def known_embedding_dim(model: str) -> int | None:
    """Also understands names such as `openai/text-embedding-3-small` and `bge-m3:latest`."""
    return KNOWN_EMBEDDING_DIMS.get(model.rsplit("/", 1)[-1].split(":", 1)[0].lower())
