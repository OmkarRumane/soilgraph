"""
rag/test_search.py

Quick manual sanity check for the embedding + Qdrant retrieval pipeline.
Not part of the production pipeline — a standalone script for eyeballing
whether semantic search returns sensible results during development.
"""

import os
import requests
from dotenv import load_dotenv

load_dotenv()

OLLAMA_BASE_URL = os.environ["OLLAMA_BASE_URL"]
EMBEDDING_MODEL = os.environ["EMBEDDING_MODEL"]
QDRANT_URL = os.environ["QDRANT_URL"]
QDRANT_COLLECTION = os.environ["QDRANT_COLLECTION"]


def search(query: str, limit: int = 3):
    resp = requests.post(
        f"{OLLAMA_BASE_URL}/api/embeddings",
        json={"model": EMBEDDING_MODEL, "prompt": query},
    )
    vector = resp.json()["embedding"]

    result = requests.post(
        f"{QDRANT_URL}/collections/{QDRANT_COLLECTION}/points/search",
        json={"vector": vector, "limit": limit, "with_payload": True},
    )
    return result.json()["result"]


if __name__ == "__main__":
    query = "soil biodiversity and organisms"
    hits = search(query)
    print(f"Query: {query!r}\n")
    for hit in hits:
        payload = hit["payload"]
        print(f"score={hit['score']:.3f} | {payload['chunk_id']} | {payload['section_title']}")
        print(payload["text"][:150])
        print()