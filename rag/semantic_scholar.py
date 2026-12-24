"""
rag/semantic_scholar.py

Source connector (design doc 4.1): downloads open-access PDFs found through the
Semantic Scholar Graph API into data/raw, ready for ingestion.

Usage:  python -m rag.semantic_scholar "cover crop soil organic carbon" --limit 5
"""

import argparse
import os
import re
from pathlib import Path

import requests

SEARCH_URL = "https://api.semanticscholar.org/graph/v1/paper/search"


def search(query: str, limit: int = 5) -> list[dict]:
    key = os.environ.get("SEMANTIC_SCHOLAR_API_KEY")
    r = requests.get(SEARCH_URL, timeout=30, headers={"x-api-key": key} if key else {},
                     params={"query": query, "limit": limit, "fields": "title,openAccessPdf"})
    r.raise_for_status()
    return r.json().get("data", [])


def download(papers: list[dict], out_dir: str = "data/raw") -> list[Path]:
    saved: list[Path] = []
    Path(out_dir).mkdir(parents=True, exist_ok=True)
    for paper in papers:
        url = (paper.get("openAccessPdf") or {}).get("url")
        if not url or not url.startswith("https://"):
            continue
        try:
            r = requests.get(url, timeout=60)
            r.raise_for_status()
        except requests.RequestException as e:
            print(f"  WARNING: {paper.get('title')}: {e}")
            continue
        if not r.content.startswith(b"%PDF"):
            continue
        slug = re.sub(r"[^a-z0-9]+", "-", (paper.get("title") or "paper").lower()).strip("-")[:80]
        path = Path(out_dir) / f"{slug or 'paper'}.pdf"
        path.write_bytes(r.content)
        saved.append(path)
    return saved


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("query")
    ap.add_argument("--limit", type=int, default=5)
    args = ap.parse_args()
    for saved_path in download(search(args.query, args.limit)):
        print(saved_path)
