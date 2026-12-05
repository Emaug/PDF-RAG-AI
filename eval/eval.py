"""Test av hela kedjan.

Del 1, retrieval: skicka varje fråga till /search, kolla rätt sida och rätt innehåll.
Del 2, svar:      skicka varje fråga till /ask, kolla nyckelord i svaret och "vet inte" när svaret saknas.
"""
import json
import os
import urllib.request
from pathlib import Path

INDEX_URL = os.getenv("INDEX_URL", "http://localhost:8001")
RAG_URL = os.getenv("RAG_URL", "http://localhost:8002")
QUESTIONS = Path(__file__).parent / "questions.json"
LIMIT = 5

# Fraser som betyder att modellen säger att svaret inte finns i dokumentet.
REFUSAL_PHRASES = ["don't know", "do not know", "not mentioned", "not provided",
                   "no information", "does not contain", "doesn't contain",
                   "not found", "not specified", "not stated", "cannot be determined"]


def post(url, payload):
    """POST JSON och returnera svaret som dict."""
    req = urllib.request.Request(url, data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=180) as res:
        return json.load(res)


def search(query, limit=LIMIT):
    """POST /search och returnera listan med träffar."""
    return post(f"{INDEX_URL}/search", {"query": query, "limit": limit})["hits"]


def ask(question, limit=LIMIT):
    """POST /ask och returnera svarstexten."""
    return post(f"{RAG_URL}/ask", {"question": question, "limit": limit})["answer"]


def is_refusal(answer):
    """True om svaret säger att informationen inte finns."""
    text = answer.lower().replace("’", "'")
    return any(phrase in text for phrase in REFUSAL_PHRASES)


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

# ---------- Del 1: retrieval (/search) ----------
print("=== Retrieval (/search) ===")
tested = page_ok = content_ok = 0

for q in questions:
    if q.get("should_refuse"):
        print(f"{q['id']}  SKIP  (not_in_doc, testas mot /ask senare)")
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

# ---------- Del 2: svar (/ask) ----------
print("\n=== Svar (/ask) ===")
answered = answer_ok = refuse_tested = refuse_ok = 0

for q in questions:
    answer = ask(q["question"])
    refused = is_refusal(answer)

    if q.get("should_refuse"):
        # Svaret finns inte i dokumentet: modellen ska säga att den inte vet.
        refuse_tested += 1
        refuse_ok += refused
        status = "OK  " if refused else "MISS"
        reason = "sa vet inte" if refused else "hittade på ett svar"
    else:
        # Svaret finns: alla nyckelord ska vara med, och modellen får inte säga att den inte vet.
        missing = [w for w in q["must_contain"] if w.lower() not in answer.lower()]
        ok = not missing and not refused
        answered += 1
        answer_ok += ok
        status = "OK  " if ok else "MISS"
        reason = "sa vet inte" if refused else (f"saknar {missing}" if missing else "")

    short = " ".join(answer.split())[:100]
    print(f"{q['id']}  {status}  {reason:<20}  {short!r}")

print(f"\nRätt svar:      {answer_ok}/{answered}")
print(f"Sa 'vet inte':  {refuse_ok}/{refuse_tested}")
