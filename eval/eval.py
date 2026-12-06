"""Test av sökningen (retrieval), utan GPT.

Skicka varje fråga till /search (embedding + Qdrant), ta de 5 närmaste chunksen
och kolla att rätt sida och rätt nyckelord finns bland dem.
"""
import json
import os
import urllib.request
from pathlib import Path

INDEX_URL = os.getenv("INDEX_URL", "http://localhost:8001")
QUESTIONS = Path(__file__).parent / "questions.json"
LIMIT = 5


def post(url, payload):
    """POST JSON och returnera svaret som dict."""
    req = urllib.request.Request(url, data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=180) as res:
        return json.load(res)


def search(query, limit=LIMIT):
    """POST /search och returnera listan med träffar."""
    return post(f"{INDEX_URL}/search", {"query": query, "limit": limit})["hits"]


def page_rank(hits, expected_pages):
    """Plats (1-5) för första träffen med rätt sida, eller None."""
    for i, hit in enumerate(hits, 1):
        if set(expected_pages) & set(hit["metadata"].get("pages", [])):
            return i
    return None


def content_rank(hits, must_contain):
    """Plats (1-5) för första träffen vars text innehåller alla nyckelord, eller None."""
    for i, hit in enumerate(hits, 1):
        text = hit["text"].lower()
        if all(word.lower() in text for word in must_contain):
            return i
    return None


questions = json.loads(QUESTIONS.read_text(encoding="utf-8"))["questions"]

print("=== Retrieval (/search) ===")
tested = page_ok = content_ok = 0

for q in questions:
    if q.get("should_refuse"):
        print(f"{q['id']}  SKIP  (svaret finns inte i dokumentet)")
        continue

    hits = search(q["question"])
    p = page_rank(hits, q["expected_pages"])
    c = content_rank(hits, q["must_contain"])

    tested += 1
    page_ok += p is not None
    content_ok += c is not None

    status = "OK  " if p and c else "MISS"
    got = [hit["metadata"].get("pages") for hit in hits]
    print(f"{q['id']}  {status}  sida@{p or '-'}  innehåll@{c or '-'}  fick sidor {got}")

print(f"\nRätt sida:      {page_ok}/{tested}")
print(f"Rätt innehåll:  {content_ok}/{tested}")
