"""Routing evaluation of the web search agent (Assignment 07).

Runs the 12 ``routing`` golden questions (5 the documents answer, 5 that need
the web, 2 that neither answers) through the same pipeline as the API, with
the real Tavily search tool, and measures:

* search-decision accuracy: did the model call web_search exactly when the
  documents were not enough?
* outcome accuracy: did the answer come from the right place (or refuse)?
* extra latency of a search: median total time with vs without a search.

Each row also records the best rerank score, to show what a fixed threshold
rule would have decided on the same questions (EVAL.md compares the two).

    uv run python -m evals.run_routing_eval

Needs TAVILY_API_KEY and ANTHROPIC_API_KEY in .env, Qdrant running and the
corpus ingested for the ``final`` config (done automatically on first run).
Costs about 12-30 Sonnet calls, 12 Haiku guardrail calls and at most 24
Tavily searches. Writes ``evals/results/<date>_routing.json`` and ``.md``.
"""

import argparse
import asyncio
import json
import logging
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path

from qdrant_client import AsyncQdrantClient

from app import guardrails
from app.config import settings
from app.exceptions import UpstreamUnavailableError
from app.generation import ClaudeLLM
from app.ingestion.caption import ClaudeCaptioner
from app.ingestion.embed import create_embedders
from app.ingestion.extract import Extractor
from app.retrieval import Retrievers, create_reranker
from app.services.ask_service import answer_question
from app.services.document_service import Pipeline
from app.web_search import TavilySearcher
from evals.config import load_config
from evals.golden_set import GoldenQuestion, load_golden_set
from evals.ingest_corpus import EVAL_OWNER_ID, ingest_corpus
from evals.metrics import (
    RoutingCase,
    decision_correct,
    expected_search,
    latency_summary,
    outcome_correct,
    routing_accuracy,
)

RESULTS_DIR = Path(__file__).parent / "results"


@dataclass
class RoutingRow:
    """Everything recorded for one routing question.

    Attributes:
        id: Golden question id.
        question: The question.
        expected: ``documents``, ``web`` or ``none``.
        guardrail: The input classifier's verdict (``ok`` normally).
        searched: True if the model called web_search.
        queries: The queries it searched for.
        answer_source: Where the answer came from (``none`` = refusal or blocked).
        answer: The final answer text.
        web_urls: URLs of the web results the answer cites.
        doc_citations: ``file p.N`` of the document citations.
        best_rerank: Highest rerank score among the retrieved chunks.
        total_ms: Whole pipeline time (guardrail excluded, as in the API timings).
        web_search_ms: Time spent waiting for searches.
        decision_ok: Searched exactly when it should have.
        outcome_ok: Answered from the right place (or refused correctly).
        reference: The golden reference answer, for the reader.
    """

    id: str
    question: str
    expected: str
    guardrail: str
    searched: bool
    queries: list[str]
    answer_source: str
    answer: str
    web_urls: list[str]
    doc_citations: list[str]
    best_rerank: float | None
    total_ms: float
    web_search_ms: float
    decision_ok: bool
    outcome_ok: bool
    reference: str

    def to_case(self) -> RoutingCase:
        """Return the fields the routing metrics need."""
        return RoutingCase(
            expected=self.expected,
            searched=self.searched,
            answer_source=self.answer_source,
            total_ms=self.total_ms,
            web_search_ms=self.web_search_ms,
        )


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Read the command line.

    Args:
        argv: Arguments (None = ``sys.argv``).

    Returns:
        The parsed options.
    """
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--config", default="final", help="Retrieval config (default: final)")
    return parser.parse_args(argv)


async def run_question(
    question: GoldenQuestion,
    retrievers: Retrievers,
    llm: ClaudeLLM,
    searcher: TavilySearcher,
    classifier: guardrails.InputClassifier,
    config_name: str,
) -> RoutingRow:
    """Ask one routing question through the guardrail and the agent.

    Args:
        question: The golden question.
        retrievers: Embedders, reranker and Qdrant client.
        llm: The model client.
        searcher: The real web search tool.
        classifier: The input guardrail classifier (as in the API).
        config_name: Retrieval config to use.

    Returns:
        The question's routing result.
    """
    config = load_config(config_name)
    verdict = await guardrails.check_input(question.question, [], classifier)
    if verdict != "ok":
        # The API would refuse (off_topic) or block it before the agent runs.
        return _row(question, verdict, searched=False, source="none", answer=f"[{verdict}]")

    outcome = await answer_question(
        question.question,
        [],
        EVAL_OWNER_ID,
        retrievers,
        llm,
        config=config.retrieval.to_config(),
        collection=config.collection_name(),
        searcher=searcher,
    )
    response = outcome.response
    scores = [c.rerank_score for c in response.retrieved_chunks if c.rerank_score is not None]
    return _row(
        question,
        verdict,
        searched=response.web_searched,
        source=response.answer_source,
        answer=response.answer,
        queries=response.web_queries,
        web_urls=[s.url for s in response.web_sources if s.cited],
        doc_citations=[f"{c.filename} p.{c.page_start}" for c in response.citations],
        best_rerank=max(scores) if scores else None,
        total_ms=response.timings_ms.total,
        web_search_ms=response.timings_ms.web_search,
    )


def _row(
    question: GoldenQuestion,
    verdict: str,
    *,
    searched: bool,
    source: str,
    answer: str,
    queries: list[str] | None = None,
    web_urls: list[str] | None = None,
    doc_citations: list[str] | None = None,
    best_rerank: float | None = None,
    total_ms: float = 0.0,
    web_search_ms: float = 0.0,
) -> RoutingRow:
    """Build a row and grade its decision and outcome."""
    case = RoutingCase(question.expected_route, searched, source, total_ms, web_search_ms)
    return RoutingRow(
        id=question.id,
        question=question.question,
        expected=question.expected_route,
        guardrail=verdict,
        searched=searched,
        queries=queries or [],
        answer_source=source,
        answer=answer,
        web_urls=web_urls or [],
        doc_citations=doc_citations or [],
        best_rerank=None if best_rerank is None else round(best_rerank, 4),
        total_ms=total_ms,
        web_search_ms=web_search_ms,
        decision_ok=decision_correct(case),
        outcome_ok=outcome_correct(case),
        reference=question.reference_answer,
    )


def _pct(value: float | None) -> str:
    """Format a 0-1 rate as a percentage ("n/a" when undefined)."""
    return "n/a" if value is None else f"{value:.0%}"


def _ms(value: float | None) -> str:
    """Format milliseconds as seconds ("n/a" when undefined)."""
    return "n/a" if value is None else f"{value / 1000:.1f} s"


def routing_markdown(rows: list[RoutingRow], stamp: str, config_name: str) -> str:
    """Render the routing report.

    Args:
        rows: One per question.
        stamp: Date of the run.
        config_name: Retrieval config used.

    Returns:
        Markdown with the summary, latency and per-question tables.
    """
    accuracy = routing_accuracy([row.to_case() for row in rows])
    latency = latency_summary([row.to_case() for row in rows])
    lines = [
        f"# Routing evaluation: web search agent ({stamp})",
        "",
        f"Config `{config_name}`, answer model `{settings.llm_model}`, "
        f"web search Tavily (max {settings.web_max_searches} rounds, "
        f"{settings.web_max_results} results each). {len(rows)} routing questions.",
        "",
        "| Expected route | n | Search decision correct | Outcome correct |",
        "|---|---|---|---|",
    ]
    for route, stats in accuracy["per_route"].items():
        lines.append(
            f"| {route} | {stats['n']} | {_pct(stats['search_decision'])} | "
            f"{_pct(stats['outcome'])} |"
        )
    lines += [
        f"| **all** | {accuracy['n']} | **{_pct(accuracy['search_decision'])}** | "
        f"**{_pct(accuracy['outcome'])}** |",
        "",
        "Search decision: searched for `web` and `none` questions, did not search for "
        "`documents` questions. Outcome: answer source equals the expected route "
        "(a refusal for `none`).",
        "",
        "## Latency",
        "",
        "| Median total, no search | Median total, with search | Extra per search "
        "| Median time inside searches |",
        "|---|---|---|---|",
        f"| {_ms(latency['median_total_ms_no_search'])} | "
        f"{_ms(latency['median_total_ms_with_search'])} | "
        f"{_ms(latency['median_extra_ms'])} | {_ms(latency['median_web_search_ms'])} |",
        "",
        "## Per question",
        "",
        "| id | expected | searched | source | decision | outcome | best rerank | total "
        "| query / citations |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for row in rows:
        detail = "; ".join(row.queries) or ", ".join(row.doc_citations) or row.guardrail
        if row.web_urls:
            detail += " -> " + ", ".join(row.web_urls)
        rerank = "n/a" if row.best_rerank is None else f"{row.best_rerank:.3f}"
        lines.append(
            f"| {row.id} | {row.expected} | {'yes' if row.searched else 'no'} | "
            f"{row.answer_source} | {'ok' if row.decision_ok else 'WRONG'} | "
            f"{'ok' if row.outcome_ok else 'WRONG'} | {rerank} | {_ms(row.total_ms)} | "
            f"{detail.replace('|', '/')} |"
        )
    lines += ["", "## Answers", ""]
    for row in rows:
        answer = " ".join(row.answer.split())
        lines += [f"**{row.id}** {row.question}", "", f"> {answer}", ""]
    return "\n".join(lines) + "\n"


async def main(argv: list[str] | None = None) -> None:
    """Run every routing question and write the JSON and Markdown reports.

    Args:
        argv: Command-line arguments (None = ``sys.argv``).

    Raises:
        SystemExit: If TAVILY_API_KEY is missing.
    """
    logging.basicConfig(level=logging.WARNING)
    args = parse_args(argv)
    if settings.tavily_api_key is None:
        raise SystemExit("TAVILY_API_KEY is not set in .env; the routing eval needs web search.")
    questions = [q for q in load_golden_set() if q.split == "routing"]
    expected_searches = sum(expected_search(q.expected_route) for q in questions)
    print(f"{len(questions)} routing questions ({expected_searches} should search)")

    print("Loading models (BGE-M3, BM25, reranker)")
    dense, sparse = await asyncio.to_thread(create_embedders)
    reranker = await asyncio.to_thread(create_reranker)
    api_key = settings.qdrant_api_key.get_secret_value() if settings.qdrant_api_key else None
    qdrant = AsyncQdrantClient(url=settings.qdrant_url, api_key=api_key, timeout=60)
    pipeline = Pipeline(
        extractor=Extractor(ClaudeCaptioner()), dense=dense, sparse=sparse, qdrant=qdrant
    )
    retrievers = Retrievers(dense=dense, sparse=sparse, reranker=reranker, qdrant=qdrant)
    llm = ClaudeLLM()
    classifier = guardrails.LLMClassifier(llm)
    searcher = TavilySearcher(settings.tavily_api_key.get_secret_value())
    try:
        config = load_config(args.config)
        print(f"Ingesting corpus into {config.collection_name()} (skipped if present)")
        await ingest_corpus(config, pipeline)
        rows: list[RoutingRow] = []
        for question in questions:
            try:
                row = await run_question(
                    question, retrievers, llm, searcher, classifier, args.config
                )
            except UpstreamUnavailableError:
                print(f"  {question.id}: Anthropic unavailable, recorded as a failure")
                row = _row(question, "error", searched=False, source="none", answer="[503]")
            rows.append(row)
            print(
                f"  {row.id} expected={row.expected:9} searched={row.searched!s:5} "
                f"source={row.answer_source:9} decision={'ok' if row.decision_ok else 'WRONG'}"
            )
    finally:
        await searcher.aclose()
        await qdrant.close()

    stamp = date.today().isoformat()
    RESULTS_DIR.mkdir(exist_ok=True)
    summary = {
        "date": stamp,
        "config": args.config,
        "accuracy": routing_accuracy([row.to_case() for row in rows]),
        "latency": latency_summary([row.to_case() for row in rows]),
        "rows": [asdict(row) for row in rows],
    }
    json_path = RESULTS_DIR / f"{stamp}_routing.json"
    json_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    md_path = RESULTS_DIR / f"{stamp}_routing.md"
    md_path.write_text(routing_markdown(rows, stamp, args.config), encoding="utf-8")
    print(f"Wrote {md_path}")
    print(json.dumps({"accuracy": summary["accuracy"], "latency": summary["latency"]}, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
