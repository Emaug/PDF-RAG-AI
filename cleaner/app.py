import json
import os
import re
from pathlib import Path

import requests
from fastapi import FastAPI
from pydantic import BaseModel

DOCLING_URL = os.getenv("DOCLING_URL", "http://docling:5001")

app = FastAPI(title="cleaner")


class JsonIn(BaseModel):
    json_path: str                 # e.g. "input/x.json" (Docling's result)


class HybridIn(JsonIn):
    tokenizer: str | None = None   # e.g. "BAAI/bge-m3", otherwise Docling's default
    max_tokens: int | None = None  # e.g. 512


class ChunksIn(BaseModel):
    chunks: list[dict]


class MetadataIn(ChunksIn):
    json_path: str                 # same file as for /hybrid, used to find the images
    image_folder: str | None = None  # folder with the picture PNGs, default "<json folder>/<name>_images"


@app.get("/info")
def info():
    """Describes the service, so an orchestrator knows what it takes and returns."""
    return {
        "service": "cleaner",
        "chunkers": ["hierarchical", "hybrid"],
        "pipeline": ["hybrid", "clean", "contextualize", "metadata"],
        "hybrid_params": ["tokenizer", "max_tokens"],   # set after the embedding model
        "output": {"id": "str", "text": "str", "metadata": "dict"},
    }


def docling_chunk(chunker, json_path, extra=None):
    """Send Docling's JSON to /v1/chunk/<chunker>/file and get chunks with raw text back."""
    with open(json_path, "rb") as f:
        r = requests.post(
            f"{DOCLING_URL}/v1/chunk/{chunker}/file",
            files={"files": (os.path.basename(json_path), f, "application/json")},
            data={
                "convert_from_formats": "json_docling",  # already converted, no PDF parsing
                "chunking_use_markdown_tables": "true",
                "chunking_include_raw_text": "true",     # get raw_text (without headings)
                **(extra or {}),
            },
            timeout=300,
        )
    r.raise_for_status()
    chunks = r.json()["chunks"]
    for c in chunks:
        c.pop("text", None)  # raw text only, /contextualize builds "text"
    return {"count": len(chunks), "chunks": chunks}


@app.post("/hierarchical")
def hierarchical(body: JsonIn):
    """One chunk per document element."""
    return docling_chunk("hierarchical", body.json_path)


@app.post("/hybrid")
def hybrid(body: HybridIn):
    """Chunks sized after the tokenizer's max length."""
    extra = {}
    if body.tokenizer:
        extra["chunking_tokenizer"] = body.tokenizer
    if body.max_tokens:
        extra["chunking_max_tokens"] = str(body.max_tokens)
    return docling_chunk("hybrid", body.json_path, extra)


@app.post("/contextualize")
def contextualize(body: ChunksIn):
    """Same chunks + "text" = headings + captions + raw_text (what gets embedded)."""
    for c in body.chunks:
        parts = (c.get("headings") or []) + (c.get("captions") or []) + [c.get("raw_text", "")]
        c["text"] = "\n".join(parts)
    return {"count": len(body.chunks), "chunks": body.chunks}


def clean_latex(latex):
    """'\\ A t t e n t i o n ( Q , K , V )' -> 'Attention(Q,K,V)'"""
    latex = re.sub(r"^\\\s+", "", latex.strip())     # remove a lone '\' at the start
    words = []
    for tok in latex.split():
        prev = words[-1] if words else ""
        if len(tok) == 1 and tok.isalnum() and re.fullmatch(r"[A-Za-z0-9.]+", prev):
            words[-1] = prev + tok                    # 'A t t' -> 'Att'
        elif tok == "." and prev.isdigit():
            words[-1] = prev + tok                    # '0 . 5' -> '0.5'
        else:
            words.append(tok)
    latex = " ".join(words)
    latex = re.sub(r"\s*([_^{}()\[\]=,+\-&])\s*", r"\1", latex)  # no spaces around symbols
    return latex.replace("soft \\max", "\\mathrm{softmax}")      # 'soft \max' -> softmax


def clean_text(text):
    """Clean a text: formulas between $$...$$ + double spaces."""
    text = re.sub(r"\$\$(.+?)\$\$", lambda m: f"$${clean_latex(m.group(1))}$$", text, flags=re.S)
    text = re.sub(r"[ \t]+", " ", text)               # many spaces -> one (line breaks kept)
    return text.strip()


@app.post("/clean")
def clean(body: ChunksIn):
    """Same chunks with raw_text cleaned, empty ones removed."""
    chunks = [c for c in body.chunks if c.get("raw_text", "").strip()]
    for c in chunks:
        c["raw_text"] = clean_text(c["raw_text"])
    return {"count": len(chunks), "chunks": chunks}


def picture_files(doc, image_folder):
    """Caption ref -> PNG file. Chunks point at the caption, not at the picture."""
    files = {}
    for i, pic in enumerate(doc.get("pictures", [])):
        page = pic["prov"][0]["page_no"] if pic.get("prov") else "x"
        for cap in pic.get("captions", []):
            files[cap["$ref"]] = f"{image_folder}/picture_{i}_page{page}.png"
    return files


@app.post("/metadata")
def metadata(body: MetadataIn):
    """Last step. Out: [{"id", "text", "metadata"}], the format the index service takes."""
    json_path = Path(body.json_path)
    base = json_path.stem.replace("_formulas", "")
    pictures = picture_files(json.loads(json_path.read_text(encoding="utf-8")),
                             body.image_folder or f"{json_path.parent}/{base}_images")
    out = []
    for c in body.chunks:
        refs = c.get("doc_items") or []
        out.append({
            "id": f"{base}.pdf#{c['chunk_index']}",        # stable: same chunk gets the same id
            "text": c["text"],                             # what gets embedded
            "metadata": {
                "document": f"{base}.pdf",
                "chunk_index": c["chunk_index"],
                "heading": " › ".join(c.get("headings") or []),
                "pages": c.get("page_numbers") or [],
                "raw_text": c["raw_text"],                 # shown / sent to the LLM
                "has_formula": "$$" in c["raw_text"],
                "images": [pictures[r] for r in refs if r in pictures],
                "doc_items": refs,                         # link back to Docling's JSON
            },
        })
    return {"count": len(out), "chunks": out}
