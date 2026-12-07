"""Application settings: every constant, threshold and secret lives here.

Values come from environment variables or the `.env` file (pydantic-settings).
Other modules import `settings` and never read `os.environ` directly, so tuning
a value (for example the refusal threshold) means changing exactly one place.
"""

import secrets
from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr, ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Typed configuration for the whole application.

    Field names map to upper-case environment variables (``database_url`` reads
    ``DATABASE_URL``). Secrets use ``SecretStr`` so they print as ``**********``
    in logs, tracebacks and screen recordings.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        # "KEY=" counts as unset, so a blank required secret fails at startup
        # with "field required" instead of a confusing connection error later.
        env_ignore_empty=True,
        # Unknown keys in .env (e.g. notes for other tools) must not crash startup.
        extra="ignore",
    )

    # --- Secrets and connection strings -------------------------------------
    database_url: SecretStr
    # Optional here so the app runs without it; the test suite requires it.
    test_database_url: SecretStr | None = None
    jwt_secret_key: SecretStr
    anthropic_api_key: SecretStr
    qdrant_url: str = "http://localhost:6333"
    # Only needed for a hosted Qdrant; the local Docker container has no key.
    qdrant_api_key: SecretStr | None = None
    langfuse_public_key: SecretStr | None = None
    langfuse_secret_key: SecretStr | None = None
    langfuse_host: str = "https://cloud.langfuse.com"
    # Separates local experiments from the deployed app in the Langfuse UI.
    langfuse_environment: str = "dev"
    # Web search (Tavily). Without a key the agent has no web tool and answers
    # from the documents only, exactly as before.
    tavily_api_key: SecretStr | None = None

    # --- Auth ---------------------------------------------------------------
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 60

    # --- Files and upload limits --------------------------------------------
    upload_dir: str = "uploads"
    max_upload_mb: int = 25
    # Uploads with more chunks return 202 and are embedded in a background
    # task. Embedding costs ~1 s per chunk on CPU, so 120 keeps a 201 upload
    # around two minutes. Chunks, not pages: the 51-page API spec makes 524
    # chunks while the 11-page SRO 69 makes 26.
    sync_ingest_max_chunks: int = 120
    # Known corpus files (matched by sha256) get their title, authority and
    # version date from here; other uploads count as third-party documents.
    corpus_manifest_path: str = "corpus/manifest.jsonl"
    # Zip-bomb limits for DOCX/PPTX (both are zip files): a tiny upload must not
    # be allowed to expand into gigabytes when it is unpacked.
    max_unzipped_mb: int = 200
    max_zip_ratio: int = 100

    # --- Extraction ---------------------------------------------------------
    # A PDF page with less text than this has no real text layer (a scan or a
    # screenshot), so it goes to OCR or captioning instead of PyMuPDF.
    min_text_chars_per_page: int = 50
    # Share of the page covered by images above which a low-text page is treated
    # as a screenshot and captioned by the small Claude model.
    caption_min_image_ratio: float = 0.4
    # A page with a text layer whose image covers at least this share of it is
    # a scan with OCR text: its font sizes follow the scan and mean nothing.
    scanned_page_image_ratio: float = 0.9
    # A header/footer line repeated on more than this share of pages is removed.
    repeated_line_ratio: float = 0.5
    # Running headers/footers sit in the top/bottom 8% of a PDF page.
    pdf_margin_ratio: float = 0.08
    # Text this much bigger than the body font is a heading (14 pt vs 12 pt body).
    heading_size_ratio: float = 1.1
    # Text at most this share of the body font is a footnote or a footnote
    # marker (8 pt notes, 5-9 pt superscript numbers vs 12 pt body).
    small_font_ratio: float = 0.8
    # Captions run in parallel, but at most this many at once, to stay well
    # under the API rate limit.
    caption_concurrency: int = 4
    # Longest side of the PNG sent for captioning; about what the model reads
    # without downscaling, and small enough to keep image tokens cheap.
    caption_image_px: int = 1500

    # --- Ingestion: embeddings, chunking, Qdrant index ----------------------
    embedder: Literal["local", "api"] = "local"
    embedding_model: str = "BAAI/bge-m3"
    embedding_dim: int = 1024
    sparse_model: str = "Qdrant/bm25"
    reranker_model: str = "BAAI/bge-reranker-v2-m3"
    chunk_size: int = 500
    chunk_overlap: int = 75
    # The fixed_512 strategy exists only as the evaluation baseline.
    fixed_chunk_size: int = 512
    fixed_chunk_overlap: int = 50
    # Chunk sizes are in tokens; we measure characters and assume ~4 per token.
    # Exact counts do not matter (BGE-M3 accepts 8192 tokens) and this keeps the
    # chunker free of a tokenizer download, so tests stay fast and offline.
    chars_per_token: int = 4
    # A JSON sample stays whole up to this size (it is only useful complete);
    # bigger ones are split like normal text. BGE-M3 reads up to 8192 tokens.
    max_json_chunk_tokens: int = 2000
    # Longest text BGE-M3 reads per chunk. The library default (512) would
    # silently cut off long JSON samples and rules; 2048 covers our largest
    # chunks (2000-token JSON) plus the context header.
    embed_max_tokens: int = 2048
    # Texts the model processes together. Measured on CPU (8 threads): batch 1
    # = 0.99 s/chunk, 4 = 1.41 s, 8 = 1.88 s; a batch is padded to its longest
    # text and a CPU gains nothing from parallel rows. Use 16-32 on a GPU.
    embed_batch_size: int = 1
    # CPU threads for the embedding model; 0 = all cores. torch's default uses
    # half the logical cores, measured 1.9x slower here.
    embed_threads: int = 0
    qdrant_collection: str = "fbr_di_final"
    qdrant_timeout_s: int = 10
    # Attempts per Qdrant call (first try + retries) before answering 503.
    qdrant_max_retries: int = 3
    hnsw_m: int = 16
    hnsw_ef_construct: int = 100

    # --- Retrieval ----------------------------------------------------------
    candidates: int = 30  # prefetch size for each of dense and bm25
    top_k: int = 6  # chunks passed to the LLM after reranking
    # Below this best raw rerank score retrieval refuses without calling the LLM.
    # Tune-split sweep (2026-11-20): answerable and unanswerable scores overlap
    # (correct answers scored as low as 0.06), so 0.30 refused 24% of answerable
    # questions. 0.03 only refuses when retrieval finds essentially nothing; the
    # LLM's "answerable" flag does the finer check. Confirmed in Phase 6 on real
    # answers (evals/results/2026-11-20_final_full.md): at 0.03 the model already
    # refused 5/5 unanswerable questions with 4% false refusals; 0.10 would add
    # 12 points of false refusals and catch no extra unanswerable question.
    refusal_threshold: float = 0.03
    # RRF constant: score = sum of 1 / (k + rank). Qdrant's default is 2, which
    # lets a single list's rank 1 dominate; 60 (from the original RRF paper)
    # rewards chunks that rank well in BOTH the dense and the bm25 list.
    rrf_k: int = 60
    # Added to the rerank score (0-1) when a chunk contains an exact code from
    # the question (0052, SN009, 150XF). Large enough to lift a correct row past
    # a near-tie, small enough not to beat a clearly better passage.
    exact_token_boost: float = 0.15
    # Added to the rerank score by source type: when two passages answer the
    # question about equally well, the binding law should come first.
    authority_boosts: dict[str, float] = {
        "law": 0.05,
        "official_guidance": 0.03,
        "faq": 0.03,
        "third_party": 0.0,
    }
    # Longest question + passage the reranker reads. Most chunks are under 300
    # tokens; 1024 covers long rules without the cost of the model's 8192 max.
    rerank_max_tokens: int = 1024
    # Pairs scored per model call. A batch is padded to its longest pair, so on
    # CPU bigger batches only add work: measured on 30 real pairs, batch 1 =
    # 33 s, batch 8 = 51 s. Use 16-32 on a GPU.
    rerank_batch_size: int = 1
    # Fused candidates passed to the reranker (each pair costs ~1 s on CPU).
    # 15 halves reranking time vs all 30; the eval checks that quality holds.
    rerank_candidates: int = 15

    # --- LLM ----------------------------------------------------------------
    llm_model: str = "claude-sonnet-5-5"
    small_model: str = "claude-haiku-5-5"
    # The judge grades the answers in the evaluation. A different, stronger
    # model than the answerer, because a model tends to grade its own style kindly.
    judge_model: str = "claude-opus-5-5"
    # Float so a tiny value (LLM_TIMEOUT_S=0.01) can demonstrate the 503 path.
    llm_timeout_s: float = 30.0
    llm_max_retries: int = 3
    # No temperature: Sonnet 5.5 rejects it (400). Effort sets how much the
    # model reasons before answering; medium is enough to read six passages
    # and cite them, low is enough to rewrite a follow-up question.
    answer_effort: Literal["low", "medium", "high"] = "medium"
    rewrite_effort: Literal["low", "medium", "high"] = "low"
    # Caps on generated tokens. An answer with citations and background is far
    # below 4096; a cap stops a runaway reply from costing more than it should.
    answer_max_tokens: int = 4096
    rewrite_max_tokens: int = 512
    # Earlier turns sent with a follow-up question (user + assistant messages).
    history_max_turns: int = 6
    # Fixed texts, one per answer language. Code adds them (not the model), so
    # they are exact and the evaluation can recognise them. Keys are ISO 639-1
    # codes as returned by generation.detect_language; "en" is the fallback.
    refusal_messages: dict[str, str] = {
        "en": "I couldn't find this in your documents.",
        "ur": "مجھے یہ معلومات آپ کی دستاویزات میں نہیں ملیں۔",
    }
    empty_index_messages: dict[str, str] = {
        "en": (
            "You don't have any searchable documents yet. Upload a document (or wait until "
            "it finishes processing), then ask about it."
        ),
        "ur": (
            "آپ کی کوئی قابلِ تلاش دستاویز ابھی موجود نہیں۔ پہلے کوئی دستاویز اپ لوڈ کریں "
            "(یا اس کی پروسیسنگ مکمل ہونے کا انتظار کریں)، پھر اس کے بارے میں سوال پوچھیں۔"
        ),
    }
    legal_disclaimers: dict[str, str] = {
        "en": "This is not legal advice; check the cited rule.",
        "ur": "یہ قانونی مشورہ نہیں ہے؛ حوالہ دیا گیا قاعدہ خود دیکھ لیں۔",
    }
    off_topic_messages: dict[str, str] = {
        "en": (
            "I can only answer questions about your uploaded documents, such as FBR Digital "
            "Invoicing rules, fields and error codes. Please ask about those."
        ),
        "ur": (
            "میں صرف آپ کی اپ لوڈ کی گئی دستاویزات کے بارے میں سوالات کے جواب دے سکتا ہوں، "
            "جیسے FBR ڈیجیٹل انوائسنگ کے قواعد، فیلڈز اور ایرر کوڈز۔ "
            "براہِ کرم انہی کے بارے میں پوچھیں۔"
        ),
    }
    # Blocked (injection/jailbreak) is a 400 error body with a fixed message that
    # tells an attacker nothing about which check fired. It stays English, like
    # every other API error; only answers (200s) follow the question's language.
    blocked_message: str = (
        "Sorry, I can't help with that request. Please ask a question about your documents."
    )
    # The verdict JSON is a few tokens; a small cap keeps the call cheap.
    classifier_max_tokens: int = 64

    # --- Web search agent ---------------------------------------------------
    # The answering model gets a web_search tool and decides itself whether the
    # documents are enough. False (or no TAVILY_API_KEY) = documents only.
    web_search_enabled: bool = True
    tavily_url: str = "https://api.tavily.com/search"
    # Rounds of tool calls per question. One search is the normal case; a
    # second lets the model refine a query that found nothing useful. A cap
    # keeps cost and latency bounded whatever the model decides.
    web_max_searches: int = 2
    # Results per search: enough for two or three sources, few enough that
    # the prompt stays small (each result is capped below).
    web_max_results: int = 5
    web_result_max_chars: int = 1500
    web_timeout_s: float = 15.0
    # Attempts per search (first try + retries) before the tool reports an error.
    web_max_retries: int = 2
    # Code (not the model) puts this in front of every web answer, so a user can
    # never mistake web text for something their documents say.
    web_answer_labels: dict[str, str] = {
        "en": "From the web (not your documents):",
        "ur": "ویب سے (آپ کی دستاویزات سے نہیں):",
    }
    # Refusal after the model searched the web too: both sources were tried.
    web_refusal_messages: dict[str, str] = {
        "en": "I couldn't find this in your documents or on the web.",
        "ur": "مجھے یہ معلومات نہ آپ کی دستاویزات میں ملیں اور نہ ہی ویب پر۔",
    }
    web_disclaimers: dict[str, str] = {
        "en": "Web sources can be outdated or wrong; check the linked pages.",
        "ur": "ویب ذرائع پرانے یا غلط ہو سکتے ہیں؛ دیے گئے لنکس خود دیکھ لیں۔",
    }
    # USD per million tokens (Anthropic list prices, Nov 2026). Our code turns
    # token counts into cost with this table instead of relying on Langfuse's
    # built-in prices, which may not know models this new. Cache reads cost
    # ~10% of input and cache writes 125%; we send no cache_control today, so
    # those rows only matter if prompt caching is switched on later.
    model_prices: dict[str, dict[str, float]] = {
        "claude-sonnet-5-5": {"input": 2.0, "output": 10.0, "cache_read": 0.10, "cache_write": 2.5},
        "claude-haiku-5-5": {"input": 0.1, "output": 0.5, "cache_read": 0.01, "cache_write": 0.125},
        "claude-opus-5-5": {"input": 4.0, "output": 20.0, "cache_read": 0.20, "cache_write": 5.0},
    }
    # Random marker in the system prompt; if it ever appears in an answer, the
    # prompt leaked. A fresh value per process is fine because it is never stored.
    prompt_canary: str = Field(default_factory=lambda: f"CANARY-{secrets.token_hex(8)}")

    # --- API ----------------------------------------------------------------
    # Per user, on /ask (slowapi syntax). Each question costs model calls and
    # ~20 s of CPU reranking, so one user must not be able to flood it.
    rate_limit: str = "20/minute"
    cors_origins: list[str] = ["http://localhost:5173"]
    log_level: str = "INFO"
    # Attempts to open a database connection per request before answering 503.
    db_max_retries: int = 3
    # A health check must answer quickly, so each dependency gets a short timeout.
    health_timeout_s: float = 3.0

    @staticmethod
    def localised(texts: dict[str, str], language: str) -> str:
        """Pick the fixed text for a language, falling back to English.

        Args:
            texts: One of the ``*_messages`` / ``legal_disclaimers`` maps.
            language: ISO 639-1 code, e.g. ``en`` or ``ur``.

        Returns:
            The text in that language, or the English one if it has none.
        """
        return texts.get(language, texts["en"])


@lru_cache
def get_settings() -> Settings:
    """Build the settings once and reuse the same object afterwards.

    Returns:
        The cached `Settings` instance.

    Raises:
        RuntimeError: If a setting is missing or invalid. Only field names are
            reported, because pydantic's own message echoes the raw input values,
            which would print real secrets on screen.
    """
    try:
        return Settings()  # type: ignore[call-arg]  # required fields come from .env
    except ValidationError as exc:
        fields = ", ".join(".".join(map(str, err["loc"])).upper() for err in exc.errors())
        raise RuntimeError(f"Invalid or missing settings in .env: {fields}") from None


settings = get_settings()
