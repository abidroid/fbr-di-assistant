# FBR Digital Invoicing Assistant

A production-style **Retrieval-Augmented Generation (RAG) service** behind a FastAPI API. Users sign
up, upload documents (PDF, DOCX, PPTX, TXT, MD) and ask questions in plain language. The service
answers **only from the uploaded documents**, cites every claim with the page and section it came
from, and gives a clear refusal (*"I couldn't find this in your documents."*) when the answer is not
there.

The demo corpus is the official **FBR Digital Invoicing (DI)** document set: the Sales Tax Act and
Rules, the DI SROs, PRAL's DI API technical specification and user manual, the IRIS portal manual
and the FBR DI FAQs. The target user is an **ERP/POS developer integrating with FBR**, who needs
exact answers such as "what does error 0052 mean?" or "which scenarios must a steel manufacturer
test?", with the rule behind them.

Portfolio 1 (Production RAG Service), IEC Cohort 35.

**Live app:** https://77-216-135-245.sslip.io · **API docs (Swagger):**
https://77-216-135-245.sslip.io/api/docs · see [Deployment](#deployment).

---

## Contents

- [Features](#features)
- [Architecture](#architecture)
- [Tech stack](#tech-stack)
- [Project structure](#project-structure)
- [Corpus](#corpus)
- [Setup](#setup)
- [Running](#running)
- [API reference](#api-reference)
- [Evaluation results](#evaluation-results) (full detail in [EVAL.md](EVAL.md))
- [Deployment](#deployment)
- [Development process](#development-process)
- [Security notes](#security-notes)

---

## Features

**Documents**
- Upload PDF, DOCX, PPTX, TXT and MD files (max 25 MB) through the API or the web UI.
- Text extraction with PyMuPDF (tables converted to Markdown), Docling for DOCX/PPTX and OCR of
  scanned pages, and **screenshot captioning** with Claude Haiku for image-only pages.
- **Structure-aware chunking**: legal sections/rules, error-code rows, scenario-matrix rows with
  their headers, whole JSON samples, FAQ Q&A pairs and captions each stay in one chunk. Every chunk
  gets a `Doc title > section path` header before embedding.
- Metadata on every chunk: document id, file name, page range, section path, chunk type, authority
  (law / official guidance / third party), version date, OCR and suspicious-text flags.
- **Duplicate detection** by SHA-256 per user (409 with the existing document id).
- **Delete** removes the file, the database row and every vector of the document.
- File validation: magic bytes, size, zip bombs, encrypted and corrupt PDFs.

**Answers**
- **Hybrid retrieval**: BGE-M3 dense vectors + BM25 sparse vectors, fused with Reciprocal Rank
  Fusion, then reranked with a cross-encoder (`bge-reranker-v2-m3`).
- Exact-token boost for codes such as `0052`, `SN009`, `150XF`, and an authority boost
  (law > official guidance > third party).
- Answers from Claude Sonnet as validated JSON. **Citations are built by code from chunk metadata**,
  not by the model; invented `[n]` references are removed, and an answer with no valid citation is
  regenerated once and then refused.
- Refusal when the best rerank score is below the tuned threshold, or when the model finds no answer.
- **Agentic web search** (Assignment 07): the answering model also has a `web_search` tool
  (Tavily) and decides itself, through tool calling, whether your documents answer the question.
  If they do not, it searches the web and answers from the results. Those answers are labelled
  "From the web (not your documents)", cite `[W1]`-style markers and list their URLs in
  `web_sources`, never in `citations`. If neither source answers, it refuses. Web text is treated
  as data only. See [DESIGN.md](DESIGN.md#web-search-agent-assignment-07).
- Follow-up questions rewritten into standalone questions using the last 6 turns.
- **Urdu**: ask in Urdu, get the answer, refusal and disclaimer in Urdu (BGE-M3 matches Urdu
  questions to English chunks without translation).

**Safety and operations**
- **Guardrails**: empty / too-long questions, off-topic questions, prompt injection and jailbreak
  attempts (rules + Haiku classifier), hidden instructions planted inside documents (flagged and
  treated as data), and an output check that blocks leaks of the system prompt canary, API keys or
  JWT-like strings.
- **JWT authentication** (argon2 password hashing); every user sees only their own documents.
  Another user's document id returns 404.
- Rate limiting on `/ask` (20/minute), timeouts and retries with exponential backoff on every
  external call (503 after retries), one consistent error body everywhere.
- **Observability**: Langfuse traces for every pipeline step (guardrails, retrieval, rerank,
  generation) with token usage and cost, one structured log line per request with a request id, and
  a metrics report with p50/p95 latency, tokens, cost per question and error rate.

**Frontend**
- React + Vite + TypeScript, Tailwind CSS v4 and shadcn/ui: login/signup, drag-and-drop upload,
  documents table, chat with clickable `[n]` citations, and a **retrieved-chunks panel** showing the
  chunk count, cosine similarity and rerank score of every chunk.
- A **web sources panel** next to the retrieved chunks whenever the assistant searched: the
  queries, search time and each result (title link, URL, snippet, cited / suspicious flags). An
  answer badge says whether it came from your documents or the web.

---

## Architecture

```text
UPLOAD  React -> POST /documents
          -> ingestion.validate   (size, magic bytes, zip bomb, encrypted/corrupt PDF)
          -> ingestion.extract    (PyMuPDF / Docling / OCR / Haiku captions)
          -> ingestion.chunk      (structure-aware, context header)
          -> ingestion.embed      (BGE-M3 dense 1024-d + BM25 sparse)
          -> ingestion.store      (Qdrant: named vectors "dense" + "bm25")
          -> document row in Neon PostgreSQL (status ready)

ASK     React -> POST /ask
          -> guardrails.check_input        (length, rules, Haiku classifier)
          -> follow-up rewrite             (Haiku, only when there is history)
          -> retrieval: dense top 30 + bm25 top 30 -> RRF fusion
                     -> rerank top 15 (bge-reranker-v2-m3) -> boosts -> top 6
          -> web search on (TAVILY_API_KEY set):
               agent loop: Sonnet(chunks + question, tools=[web_search]) decides:
                 answer from documents | call web_search -> Tavily -> answer from web | refuse
             web search off:
               best score below threshold? -> "I couldn't find this in your documents."
               generation                  (Sonnet, JSON answer, citations built by code)
          -> guardrails.check_output       (canary / key / JWT leak check)
          -> AskResponse (answer, citations, retrieved chunks with scores, timings)
        every step traced in Langfuse; one log line per request
```

**Layering.** `routes -> services -> (ingestion | retrieval | generation | guardrails) -> models / db / qdrant`.
Routes only parse input and call one service function. Services and pipeline modules raise domain
exceptions (`app/exceptions.py`); a single handler in `app/main.py` maps them to HTTP status codes.
All settings and thresholds live in `app/config.py`. Heavy models (BGE-M3, BM25, reranker) load once
in the FastAPI lifespan and are injected through `app/deps.py`; CPU-bound work runs in a thread so the
event loop stays free.

---

## Tech stack

| Concern | Choice |
| --- | --- |
| API | FastAPI (async), Pydantic v2, pydantic-settings |
| Text extraction | PyMuPDF (text + tables), Docling (DOCX/PPTX, OCR), python-pptx, python-docx |
| Chunking | Own structure-aware chunker; LangChain text splitter as fallback (~500 tokens, 75 overlap) |
| Embeddings | BGE-M3 dense (1024-d, cosine), local on CPU, via FlagEmbedding |
| Sparse / keyword | BM25 via fastembed `Qdrant/bm25` (IDF in Qdrant) |
| Reranker | `BAAI/bge-reranker-v2-m3` cross-encoder |
| Vector DB | Qdrant 1.20 (Docker), HNSW m=16 ef_construct=100, payload indexes |
| LLM | Anthropic API: `claude-sonnet-5-5` (answers), `claude-haiku-5-5` (rewrite, captions, guardrail classifier), `claude-opus-5-5` (evaluation judge) |
| Relational DB | Neon serverless PostgreSQL, SQLAlchemy 2.0 async + asyncpg, Alembic migrations |
| Auth | PyJWT (HS256), pwdlib argon2 |
| Resilience | tenacity retries, timeouts, slowapi rate limiting |
| Observability | Langfuse Cloud, request-id logging middleware |
| Frontend | React, Vite, TypeScript, Tailwind CSS v4, shadcn/ui, TanStack Query, React Router |
| Testing | pytest, pytest-asyncio, httpx, Jupyter notebooks |
| Tooling | uv (Python 3.12), ruff (lint + format, Google docstrings) |

---

## Project structure

```text
app/
  main.py               create_app(): middleware, routers, exception handlers, lifespan
  config.py             Settings: every constant and threshold
  db.py                 async engine (Neon fixes), session factory, get_db()
  models.py             SQLAlchemy ORM: User, Document
  schemas.py            Pydantic request/response models with examples
  security.py           argon2 hashing, JWT encode/decode
  exceptions.py         domain exceptions
  deps.py               session, current user and model/client dependencies
  routes/               auth.py, documents.py, ask.py, health.py (thin routers)
  services/             auth_service.py, document_service.py, ...
  ingestion/            validate.py, extract.py, chunk.py, embed.py, store.py
  retrieval.py          hybrid search, RRF, rerank, boosts, threshold
  generation.py         prompt, LLM call, JSON parsing, citation check, refusal, web search agent loop
  guardrails.py         input checks, output leak check, suspicious-text flagging
  observability.py      logging, request-id middleware, Langfuse tracing
  web_search.py         web_search tool: Tavily client, escaped <web_result> blocks, test fake
alembic/                database migrations
evals/
  golden_set.jsonl      50 English + 8 Urdu questions, plus 12 web-routing questions
  configs/*.yaml        baseline, structure_dense, structure_hybrid, final
  metrics.py            hit rate@k, recall@k, MRR, routing accuracy, search latency
  run_eval.py           one command: ingest, retrieve, answer, judge, report
  run_routing_eval.py   web search routing evaluation (Assignment 07)
  judge.py              LLM-as-judge and faithfulness/correctness scoring
  results/              dated JSON + Markdown reports
notebooks/              01_extract ... 05_answer (committed with outputs)
tests/                  API tests + unit/ tests + fixtures/ (corrupt, zip bomb, planted instruction)
corpus/                 README.md, manifest.jsonl, faqs.jsonl (PDFs are git-ignored)
scripts/                build_faqs.py, download_legal_refs.py, metrics_report.py
frontend/               React app (see frontend/README.md)
docs/                   DEVELOPMENT_PLAN.md, learning-logs/, ai-logs/
DESIGN.md               design decisions, incl. the web search agent
EVAL.md                 all evaluation results, incl. web search routing
```

---

## Corpus

| Folder | Documents | Indexed |
| --- | --- | --- |
| `corpus/legal/` | Sales Tax Act 1990 (to 30.06.2026), Sales Tax Rules 2006 (to 31.07.2026), SRO 69(I)/2025, SRO 709(I)/2025, SRO 2071(I)/2025, Extension for Integration (June 2025) | Yes |
| `corpus/technical/` | DI API Technical Documentation v1.12, DI User Manual v1.5 (PRAL) | Yes |
| `corpus/portal/` | IRIS 2.0 Dashboard Manual (mostly screenshots, indexed via captions) | Yes |
| `corpus/faqs.jsonl` | FBR DI FAQs (22 Q&A + disclaimer), built by `scripts/build_faqs.py` | Yes |
| `corpus/superseded/` | Older Chapter XIV scan and May 2025 user manual | No (version experiment) |
| `corpus/extra/` | Circular 02 of 2025-26 | No (background) |

The PDFs are **not committed** (PRAL documents must not be redistributed, and all of them are public
on FBR's website). [`corpus/README.md`](corpus/README.md) lists the download link for every file and
the path to save it under; [`corpus/manifest.jsonl`](corpus/manifest.jsonl) records each file's
title, type, authority, version date, page count and SHA-256 so you can check your copy matches the
one used in the evaluation.

---

## Setup

### Prerequisites

- Windows 11 / macOS / Linux with **Python 3.12** managed by [uv](https://docs.astral.sh/uv/)
- **Docker Desktop** (for Qdrant)
- **Node.js** 20+ and npm (for the frontend)
- A **Neon** PostgreSQL project with two branches: `production` (development database) and `test`
  (used by pytest). Use the **direct** connection strings (host without `-pooler`).
- An **Anthropic API key**
- Optional: a **Langfuse Cloud** project (public key, secret key, host) for tracing. Without it,
  tracing falls back to a no-op backend.

### 1. Clone and install

```powershell
git clone https://github.com/abidroid/fbr-di-assistant.git
cd fbr-di-assistant
uv sync                      # creates .venv and installs pinned dependencies from uv.lock
```

`requirements.txt` is also provided (exported from `uv.lock`) for `pip install -r requirements.txt`.
The first run downloads the BGE-M3, BM25 and reranker model weights (a few GB) into the model cache.

### 2. Configure `.env`

```powershell
copy .env.example .env       # then fill in the values
```

| Group | Variables |
| --- | --- |
| Secrets / connections | `DATABASE_URL`, `TEST_DATABASE_URL`, `JWT_SECRET_KEY`, `ANTHROPIC_API_KEY`, `QDRANT_URL`, `QDRANT_API_KEY`, `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `LANGFUSE_HOST` |
| Auth | `JWT_ALGORITHM`, `ACCESS_TOKEN_EXPIRE_MINUTES` |
| Files | `UPLOAD_DIR`, `MAX_UPLOAD_MB`, `SYNC_INGEST_MAX_CHUNKS`, `MAX_UNZIPPED_MB`, `MAX_ZIP_RATIO` |
| Extraction | `MIN_TEXT_CHARS_PER_PAGE`, `CAPTION_MIN_IMAGE_RATIO`, `SCANNED_PAGE_IMAGE_RATIO`, ... |
| Ingestion | `EMBEDDER` (`local` / `api`), `EMBEDDING_MODEL`, `SPARSE_MODEL`, `RERANKER_MODEL`, `CHUNK_SIZE`, `CHUNK_OVERLAP`, `QDRANT_COLLECTION`, `HNSW_M`, ... |
| Retrieval | `CANDIDATES` (30), `TOP_K` (6), `RERANK_CANDIDATES` (15), `REFUSAL_THRESHOLD` (0.03), `RRF_K`, `EXACT_TOKEN_BOOST` |
| LLM | `LLM_MODEL`, `SMALL_MODEL`, `LLM_TIMEOUT_S`, `LLM_MAX_RETRIES`, optional `PROMPT_CANARY` |
| Web search | `TAVILY_API_KEY` (free at tavily.com; empty = documents only), `WEB_SEARCH_ENABLED` (true), `WEB_MAX_SEARCHES` (2), `WEB_MAX_RESULTS` (5), `WEB_TIMEOUT_S` |
| API | `RATE_LIMIT`, `CORS_ORIGINS`, `LOG_LEVEL`, `HEALTH_TIMEOUT_S` |

Only the secrets group must be filled in; everything else has a sensible default in `app/config.py`.
Neon strings end in `?sslmode=require&channel_binding=require`, which asyncpg rejects; `app/db.py`
converts them automatically, so paste them as Neon gives them. Generate a JWT secret with
`uv run python -c "import secrets; print(secrets.token_urlsafe(48))"`.

### 3. Start Qdrant and create the tables

```powershell
docker compose up -d qdrant          # dashboard: http://localhost:6333/dashboard
uv run alembic upgrade head          # creates users and documents in Neon
```

### 4. Download the corpus (optional, for the demo and evaluation)

Download the PDFs listed in [`corpus/README.md`](corpus/README.md) into the same paths.

---

## Running

### API

```powershell
uv run fastapi dev app/main.py
```

- Swagger UI: http://127.0.0.1:8000/docs
- Health check: http://127.0.0.1:8000/health

### Frontend

```powershell
cd frontend
copy .env.example .env      # VITE_API_URL=http://127.0.0.1:8000
npm install
npm run dev                 # http://localhost:5173 (the API must be running)
```

`npm run build` type-checks and writes the static site to `frontend/dist/`. See
[`frontend/README.md`](frontend/README.md) for the frontend structure.

### Tests

```powershell
uv run pytest -v
```

327 tests: API tests for every endpoint (success and failure), guardrail and edge-case tests,
user-isolation and delete-then-never-retrieved tests, and unit tests for extraction, chunking,
retrieval, citation checking, metrics and the judge. Tests never load real models or call the real
LLM: they use `FakeEmbedder`, `FakeReranker`, `FakeLLM` and `FakeClassifier` through dependency
overrides, in-memory Qdrant, and the Neon `test` branch (`TEST_DATABASE_URL`, truncated before each
test).

Pipeline stages were first checked by eye on the real corpus in `notebooks/01_extract.ipynb` to
`05_answer.ipynb`, which are committed with their outputs.

### Lint and format

```powershell
uv run ruff check . --fix
uv run ruff format .
```

### Evaluation

```powershell
# Retrieval metrics only (free): hit rate@k, recall@k, MRR, latency
uv run python -m evals.run_eval --config final

# Compare every configuration
uv run python -m evals.run_eval --config all

# Full answer evaluation with the Opus judge (calls the Anthropic API)
uv run python -m evals.run_eval --config final --stage full --split heldout

# Urdu questions plus their English originals
uv run python -m evals.run_eval --config final --language ur --split all

# Web search routing (12 routing questions; needs TAVILY_API_KEY, calls Anthropic + Tavily)
uv run python -m evals.run_routing_eval
```

Options: `--split tune|heldout|all`, `--language all|en|ur`, `--stage retrieval|full`, `--reingest`
(rebuild the collections after changing extraction or chunking code). Each config is ingested into
its own Qdrant collection, and the reports are saved as dated JSON + Markdown in `evals/results/`.

### Metrics report (Langfuse)

```powershell
uv run python scripts/metrics_report.py --last 50 --markdown
```

Prints p50/p95 latency per step, tokens, cost per question and error rate for the last traces
(`--tag api|eval|config:final`), and with `--markdown` saves the report to `evals/results/`.

---

## API reference

| Method | Path | Auth | Success | Errors |
| --- | --- | --- | --- | --- |
| POST | `/auth/signup` | public | 201 | 409 email taken, 422 |
| POST | `/auth/login` (OAuth2 password form) | public | 200 token | 401 |
| GET | `/auth/me` | token | 200 | 401 |
| POST | `/documents` (multipart file) | token | 201 ingested (202 processing for large files) | 400 empty / no text / corrupt, 401, 409 duplicate, 413 > 25 MB, 415 type, 503 |
| GET | `/documents` | token | 200 list | 401 |
| GET | `/documents/{doc_id}` | token, own only | 200 | 401, 404 |
| DELETE | `/documents/{doc_id}` | token, own only | 204 | 401, 404 |
| POST | `/ask` | token | 200 | 400 blocked by guardrail, 401, 422, 429, 503 |
| GET | `/health` | public | 200 / 503 | — |

Upload runs validation, extraction and chunking in the request. Files with more than
`SYNC_INGEST_MAX_CHUNKS` chunks (default 120) return **202** with status `processing` and are
embedded in a background task; the frontend polls `GET /documents/{doc_id}` until `ready`.

**Ask request**

```json
{"question": "What does error code 0052 mean?", "history": []}
```

**Ask response** (shortened)

```json
{
  "request_id": "…",
  "answer": "Error 0052 means … [1]",
  "answerable": true,
  "language": "en",
  "citations": [{"n": 1, "chunk_id": "…", "doc_id": "…", "filename": "di_api_technical_spec_v1.12.pdf",
                 "page_start": 0, "page_end": 0, "section_path": "…"}],
  "general_context": null,
  "chunk_count": 6,
  "retrieved_chunks": [{"n": 1, "chunk_id": "…", "filename": "…", "page_start": 0, "section_path": "…",
                        "text": "…", "similarity": 0.0, "rerank_score": 0.0}],
  "answer_source": "documents",
  "web_searched": false,
  "web_queries": [],
  "web_sources": [],
  "timings_ms": {"guardrails": 0, "retrieval": 0, "rerank": 0, "generation": 0, "web_search": 0, "total": 0}
}
```

When the model decides to search, `answer_source` is `"web"`, the answer starts with
"From the web (not your documents):" and cites `[W1]`, and each result appears in `web_sources`
as `{"n": 1, "title": "…", "url": "https://…", "snippet": "…", "cited": true, "suspicious": false}`.
`citations` holds document citations only.

**Error body** (every error, including 422 and 500):

```json
{"error": {"code": "document_not_found", "message": "…", "request_id": "…"}}
```

Full schemas and examples (including an Urdu `/ask` example) are in Swagger at `/docs`.

---

## Evaluation results

Full results, sources and analysis: **[EVAL.md](EVAL.md)**. Golden set:
[`evals/golden_set.jsonl`](evals/golden_set.jsonl) (50 English + 8 Urdu questions, plus 14
web-routing questions), labelled with document + page range.

| What | Result |
| --- | --- |
| Retrieval, `final` config (tune split, k = 5) | hit@5 0.920, recall@5 0.880, MRR 0.753 (baseline 0.720 / 0.660 / 0.451) |
| Answers (judge `claude-opus-5-5`) | faithfulness 0.909, citation support 1.000, unanswerable refused 100%, false refusals 4% |
| Urdu questions | hit@5 1.000, recall@5 0.929 (same as their English originals) |
| **Web search routing** (Assignment 07, 14 questions) | search decision **86%**, outcome **100%** (every answer from the right source, nothing invented) |
| Extra latency of a web search | **+12.6 s** median (33.2 s vs 20.7 s), mostly the extra Sonnet turn; Tavily itself ~1 s |

---

## Deployment

**Live since 28 November 2026.**

| | URL |
| --- | --- |
| App | https://77-216-135-245.sslip.io |
| API docs (Swagger) | https://77-216-135-245.sslip.io/api/docs |
| Health check | https://77-216-135-245.sslip.io/api/health |

The live instance starts empty: sign up, upload documents (for example the corpus PDFs listed in
[Corpus](#corpus)) and ask questions about them. It uses its own Neon branch, so accounts and
documents are separate from local development.

One Linux VPS (Contabo Cloud VPS 8: 8 vCPU / 24 GB RAM / 290 GB NVMe, Ubuntu 24.04, region Hub
Europe) runs three containers with Docker Compose
([`docker-compose.prod.yml`](docker-compose.prod.yml)). Neon PostgreSQL (Singapore), Anthropic and
Langfuse stay managed cloud services. The address is a free [sslip.io](https://sslip.io) name that
resolves to the server's IP, so Caddy gets a real Let's Encrypt certificate without a purchased
domain.

```text
browser --HTTPS--> caddy (:80/:443) --/api/*--> api (:8000) --> qdrant (:6333)
                     |                           |--> Neon PostgreSQL
                     +-- React app (static)       +--> Anthropic, Langfuse
```

| Container | Image | What it does |
| --- | --- | --- |
| `caddy` | [`frontend/Dockerfile`](frontend/Dockerfile) | Serves the built React app, forwards `/api/*` to the API (prefix stripped), gets and renews the HTTPS certificate automatically ([`Caddyfile`](Caddyfile)) |
| `api` | [`Dockerfile`](Dockerfile) | FastAPI with BGE-M3, BM25 and the reranker; one worker (each worker would load its own ~5 GB of models); runs as a non-root user |
| `qdrant` | `qdrant/qdrant:v1.20.1` | Vector database; no published port, reachable only by the API |

Design choices:

- **Only Caddy publishes ports.** Docker-published ports bypass the `ufw` firewall, so `api` and `qdrant` publish none.
- **Model weights live in a volume, not in the image.** They download once on first start (~4.5 GB), so the image stays small and rebuilds stay fast.
- **CPU-only torch on Linux** (`[tool.uv.sources]` in `pyproject.toml`). PyPI's Linux wheel would add several GB of CUDA libraries the server never uses.
- **Secrets stay in `.env` on the server.** They're read at container start and never copied into an image ([`.dockerignore`](.dockerignore)).
- **Evaluations run locally, never against the live app.**
- **Production has its own Neon branch.** A database shared with the laptop would list documents whose vectors and files exist only on the laptop's Qdrant and disk.

**Measured on the live server** (one question about a JSON sample in the 51-page API spec,
`timings_ms` from the response): guardrails 1.8 s, retrieval 6.0 s, **rerank 64.9 s**, generation
3.0 s, total 73.9 s. Reranking 15 candidates is pure CPU work. Here it took about 3-4x longer than on
the development laptop (~15-20 s), because the VPS's vCPUs are shared and JSON-sample chunks are
long. A GPU would bring reranking under a second (~$220-500/month, rejected for a demo). Without
code changes, `RERANK_CANDIDATES` in `.env` trades speed for quality: 8 instead of 15 roughly halves
the time. It was left at the evaluated value of 15.

### Run the production stack locally

Needs Docker Desktop and a network that reaches Neon on port 5432.

```bash
docker compose -f docker-compose.prod.yml up -d --build
docker compose -f docker-compose.prod.yml logs -f api   # first start downloads the models
```

Open https://localhost. The browser warns about Caddy's local certificate, which is expected.
The API is at https://localhost/api/docs.

### Deploy to a VPS (Ubuntu 24.04)

1. **Order the server** with your SSH public key (`ssh-keygen -t ed25519` if you have none) and log in:
   `ssh root@<server-ip>`.
2. **Secure it.** Create a normal user, then turn off password and root logins:

   ```bash
   apt update && apt upgrade -y && reboot
   # log in again as root, then:
   adduser deploy && usermod -aG sudo deploy
   mkdir -p /home/deploy/.ssh && cp ~/.ssh/authorized_keys /home/deploy/.ssh/
   chown -R deploy:deploy /home/deploy/.ssh
   chmod 700 /home/deploy/.ssh && chmod 600 /home/deploy/.ssh/authorized_keys
   ```

   Check that `ssh deploy@<server-ip>` and `sudo whoami` work **before** you lock root out. Then, as `deploy`:

   ```bash
   # A drop-in named 00-* is read first, and sshd keeps the first value it sees.
   # The image's 50-cloud-init.conf turns password login ON, so editing the main
   # sshd_config would be silently overridden.
   sudo tee /etc/ssh/sshd_config.d/00-hardening.conf > /dev/null <<'EOF'
   PasswordAuthentication no
   KbdInteractiveAuthentication no
   PermitRootLogin no
   EOF
   sudo sshd -t && sudo systemctl restart ssh
   sudo ufw allow OpenSSH && sudo ufw allow 80/tcp && sudo ufw allow 443 && sudo ufw enable
   ```

   From now on, log in with `ssh deploy@<server-ip>`. If the server was ordered without your SSH
   key, add it before step 2 (from PowerShell, asks for the root password once):
   `Get-Content $env:USERPROFILE\.ssh\id_ed25519.pub | ssh root@<server-ip> "mkdir -p ~/.ssh && cat >> ~/.ssh/authorized_keys"`.
3. **Install Docker:**

   ```bash
   curl -fsSL https://get.docker.com | sudo sh
   sudo usermod -aG docker deploy   # log out and back in afterwards
   ```

4. **Get the code and write `.env`** by hand on the server. Copy the keys from `.env.example`. The production overrides (Qdrant address, CORS, Langfuse environment) are already set in the compose file.

   ```bash
   git clone https://github.com/abidroid/fbr-di-assistant.git && cd fbr-di-assistant
   nano .env
   ```

   Give the live site **its own Neon branch** (e.g. `live`, created as "schema only") and use
   its direct connection string as `DATABASE_URL`. A database shared with your laptop would list
   documents whose vectors and files exist only on the laptop's Qdrant and disk.
   Add `DOMAIN=<server-ip-with-dashes>.sslip.io` (for example `203-0-113-5.sslip.io`). [sslip.io](https://sslip.io) resolves that name to the IP, so Let's Encrypt can issue a real certificate without buying a domain.
5. **Start the stack and migrate the database.** The first start takes a few minutes while the models download; `ps` shows `api` as `healthy` when it's ready.

   ```bash
   docker compose -f docker-compose.prod.yml up -d --build
   docker compose -f docker-compose.prod.yml run --rm api alembic upgrade head
   docker compose -f docker-compose.prod.yml ps
   ```

   On a "schema only" branch the tables already exist but Alembic's version row was not copied,
   so `upgrade` fails with `relation "users" already exists`. Run `alembic stamp head` instead
   (same `run --rm api` prefix): it records the version without touching the tables.

6. **Open the site.** The live instance starts empty: each user signs up and uploads their own
   documents in the browser. Optionally, `scripts/seed_demo.py` fills an account with the whole
   corpus from your laptop (where the PDFs are):

   ```bash
   uv run python scripts/seed_demo.py --base-url https://<domain>/api --email <demo-email>
   ```

### Operate

```bash
# Update after a push to main (the server was first deployed from feature/deploy;
# once that branch is merged, switch once with: git checkout main)
git pull && docker compose -f docker-compose.prod.yml up -d --build

# Apply a changed .env (a plain restart keeps the old environment)
docker compose -f docker-compose.prod.yml up -d --force-recreate api

# Logs (one line per request, with request_id) and status
docker compose -f docker-compose.prod.yml logs -f --tail 100 api
docker compose -f docker-compose.prod.yml ps

# Back up uploads and vectors (users and documents rows are in Neon)
docker run --rm -v fbr-di-assistant_uploads:/data -v "$PWD":/backup alpine \
  tar czf /backup/uploads.tgz -C /data .
docker run --rm -v fbr-di-assistant_qdrant_storage:/data -v "$PWD":/backup alpine \
  tar czf /backup/qdrant.tgz -C /data .
```

---

## Development process

- Built in phases, one feature branch per phase (`feature/project-setup`, `feature/auth`,
  `feature/evals-golden-set`, `feature/ingestion`, `feature/retrieval`, `feature/ask-endpoint`,
  `feature/guardrails`, `feature/observability`, `feature/frontend`, `feature/multilingual`,
  `feature/deploy`), each
  merged into `main` through a pull request with Conventional Commits.
- The phase plan is in [`docs/DEVELOPMENT_PLAN.md`](docs/DEVELOPMENT_PLAN.md).
- Built with Claude Code as a pair programmer: exported sessions are in
  [`docs/ai-logs/`](docs/ai-logs/), and the developer's own explanations of each phase are in
  [`docs/learning-logs/`](docs/learning-logs/).

---

## Security notes

- `.env` is git-ignored and never committed; `.env.example` contains names only.
- Passwords are hashed with argon2; tokens, passwords, keys and full document text are never logged.
- Uploaded files are stored per user under `UPLOAD_DIR/<owner_id>/` and deleted with the document.
- Text inside documents is treated as data, never as instructions; the system prompt carries a
  random canary, and any answer that leaks it (or an API key / JWT-like string) is replaced with a
  refusal.
- Live server: SSH accepts keys only and refuses root logins. A normal `deploy` user runs
  everything. `ufw` allows only 22, 80 and 443, and only Caddy publishes ports, so the API and
  Qdrant are unreachable from outside. HTTPS is enforced with HSTS. The API container runs as a
  non-root user, and production secrets exist only in `.env` on the server.

---

## Author

Abid — IEC Cohort 35, Portfolio 1.
