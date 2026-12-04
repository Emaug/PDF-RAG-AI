# PDF-RAG-AI

Ask questions about your PDFs and get answers with sources. One folder per module, each module is a small REST service. Change one module and the others are not affected, as long as its API stays the same.

```
input/*.json (Docling)
   │
   ▼
cleaner        /hybrid → /clean → /contextualize → /metadata
   │  [{id, text, metadata}]
   ▼
index          /index   embedding + Qdrant
               /search  hybrid, dense or keyword search with filters
   ▼
rag            /ask     question → answer with sources
```

| Module | Folder | Port | Does |
|---|---|---|---|
| docling | (image) | 5001 | Docling server, used by cleaner for chunking |
| cleaner | `cleaner/` | 8000 | Docling JSON → clean chunks with metadata |
| index | `index/` | 8001 | Embeds (OpenAI), stores and searches in Qdrant |
| rag | `rag/` | 8002 | Answers from the chunks index finds |
| orchestrator | `orchestrator/` | – | Sends data between cleaner and index, does no work itself |
| qdrant | (image) | 6333 | Vector database |

Every service has its API docs at `http://localhost:<port>/docs`.

## The contract between modules

cleaner returns, index takes:

```json
{
  "id": "paper.pdf#12",
  "text": "Heading\nCaption\nText to embed ...",
  "metadata": {
    "document": "paper.pdf",
    "chunk_index": 12,
    "heading": "3 Model › 3.2 Attention",
    "pages": [4],
    "raw_text": "Text to embed ...",
    "has_formula": true,
    "images": ["input/paper_images/picture_1_page4.png"],
    "doc_items": ["#/texts/57"]
  }
}
```

- `id` is stable: the same chunk always gets the same id.
- `text` is what gets embedded.
- `metadata` is stored next to the vector and can be filtered on.
- index uses `metadata.document` to replace a document's old chunks. The field name is set with `DOC_FIELD`.

## Run

1. Copy `.env.example` to `.env` and add `OPENAI_API_KEY`.
2. Put Docling's JSON files in `input/`.
3. `docker compose up --build`
4. Ask questions at http://localhost:8002/docs (`POST /ask`).

Index again after adding files:

```
docker compose run --rm orchestrator
```

The orchestrator asks index which tokenizer the embedding model uses, and cleaner chunks with it. `MAX_TOKENS` in `docker-compose.yaml` sets the chunk size.

## Search

`/ask` and `/search` take `mode` and `filter`:

| mode | uses | good for |
|---|---|---|
| `hybrid` (default) | meaning + keywords, merged with RRF | most questions |
| `dense` | meaning only | questions phrased differently from the text |
| `keyword` | words only | exact terms, e.g. "W-entropy" |

```json
{"question": "What is the entropy formula?",
 "filter": {"document": "paper.pdf", "has_formula": true, "pages": {"gte": 10, "lte": 12}}}
```

## Swapping a module

Point the service in `docker-compose.yaml` at another build or image, e.g. `build: https://github.com/someone/repo.git#main:folder` or `image: ghcr.io/someone/module:1.0`. If its API differs, adapt the calls in `orchestrator/main.py`.
