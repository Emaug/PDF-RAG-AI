"""Orchestrator: connects cleaner and index. Does no work itself.

1. Asks index which tokenizer the embedding model uses (GET /info)
2. Chunks each Docling JSON in input/ with that tokenizer (cleaner)
3. Sends the chunks on to index, which embeds them and stores them in Qdrant
"""

import os
import time
from pathlib import Path

import requests

CLEANER = os.getenv("CLEANER_URL", "http://cleaner:8000")
INDEX = os.getenv("INDEX_URL", "http://index:8000")
MAX_TOKENS = int(os.getenv("MAX_TOKENS", "512"))
INPUT = Path("input")


def get(url, endpoint):
    r = requests.get(f"{url}/{endpoint}", timeout=30)
    r.raise_for_status()
    return r.json()


def post(url, endpoint, body):
    r = requests.post(f"{url}/{endpoint}", json=body, timeout=600)
    r.raise_for_status()
    return r.json()


def wait_for(url, tries=60):
    """Wait until a service answers on /info (containers start at different speeds)."""
    for _ in range(tries):
        try:
            return get(url, "info")
        except requests.RequestException:
            time.sleep(2)
    raise SystemExit(f"{url} is not answering")


def run(json_path, tokenizer):
    s = post(CLEANER, "hybrid", {"json_path": json_path, "tokenizer": tokenizer, "max_tokens": MAX_TOKENS})
    s = post(CLEANER, "clean", {"chunks": s["chunks"]})
    s = post(CLEANER, "contextualize", {"chunks": s["chunks"]})
    s = post(CLEANER, "metadata", {"json_path": json_path, "chunks": s["chunks"]})
    print(f"  cleaner: {s['count']} chunks")

    r = post(INDEX, "index", {"chunks": s["chunks"]})
    print(f"  index:   {r['count']} points in '{r['collection']}'")


def main():
    wait_for(CLEANER)
    info = wait_for(INDEX)
    tokenizer = info["hf_tokenizer"]
    print(f"Embedding model: {info['model']} -> chunking with {tokenizer}, max {MAX_TOKENS} tokens\n")

    files = sorted(p for p in INPUT.glob("*.json") if not p.stem.endswith("_chunks"))
    if not files:
        raise SystemExit("No Docling JSON files in input/")
    for p in files:
        print(p.name)
        run(p.as_posix(), tokenizer)

    print("\nDone. Ask questions at http://localhost:8002/docs (POST /ask)")


if __name__ == "__main__":
    main()
