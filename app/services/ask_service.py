"""Answer one question: the /ask use case.

Flow: input guardrails (injection/jailbreak -> 400, off-topic -> polite
refusal) -> (no searchable documents -> fixed message) -> rewrite a follow-up
-> retrieve -> generate -> output leak check -> `AskResponse`.

Generation has two modes:

* Web search on (a `WebSearcher` is configured): the model always sees the
  retrieved chunks plus a ``web_search`` tool and decides itself whether to
  search. The retrieval threshold no longer refuses up front: a score rule
  deciding "documents are not enough" is exactly what the model must decide.
* Web search off: documents only; refuse without an LLM call if retrieval is
  under the threshold, as in Portfolio 1.

`answer_question` needs no database, so the evaluation runs exactly the
same pipeline as the API; `ask` adds the input guardrails and the per-user
document check.
"""

import logging
import time
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, replace

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import guardrails
from app.config import settings
from app.exceptions import GuardrailBlockedError
from app.generation import (
    LLM,
    GenerationResult,
    detect_language,
    generate,
    generate_with_tools,
    leak_markers,
    refusal,
    rewrite_followup,
)
from app.models import Document, DocumentStatus, User
from app.observability import span, trace
from app.retrieval import RetrievalConfig, RetrievalResult, RetrievedChunk, Retrievers, retrieve
from app.schemas import AskRequest, AskResponse, Citation, RetrievedChunkOut, Timings, WebSource
from app.web_search import WebSearcher

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class AskOutcome:
    """Everything one question produced; the evaluation reads the extra fields.

    Attributes:
        response: What the API returns.
        standalone_question: The question after the follow-up rewrite.
        retrieval: What retrieval found (None if it did not run).
        generation: What generation produced (None if it was skipped).
    """

    response: AskResponse
    standalone_question: str
    retrieval: RetrievalResult | None
    generation: GenerationResult | None


async def ask(
    session: AsyncSession,
    user: User,
    request: AskRequest,
    retrievers: Retrievers,
    llm: LLM,
    classifier: guardrails.InputClassifier,
    request_id: str,
    searcher: WebSearcher | None = None,
) -> AskResponse:
    """Answer a user's question from their own documents (or the web, if needed).

    Args:
        session: Database session.
        user: The user asking (only their chunks are searched).
        request: The question and optional history.
        retrievers: Embedders, reranker and Qdrant client.
        llm: The model client.
        classifier: The input guardrail classifier.
        request_id: Id of this request, echoed in the response.
        searcher: The web search tool's client; None = documents only.

    Returns:
        A cited answer or a refusal.

    Raises:
        GuardrailBlockedError: If the question is an injection or jailbreak (400).
        UpstreamUnavailableError: If Qdrant or Anthropic stay unavailable (503).
    """
    # One trace per question; every span opened below becomes part of it.
    with trace(
        "ask",
        request_id=request_id,
        user_id=user.id,
        tags=["api"],
        input={"question": request.question, "history_turns": len(request.history)},
    ) as root:
        response = await _ask(
            session, user, request, retrievers, llm, classifier, request_id, searcher
        )
        root.update(output=trace_output(response))
        return response


async def _ask(
    session: AsyncSession,
    user: User,
    request: AskRequest,
    retrievers: Retrievers,
    llm: LLM,
    classifier: guardrails.InputClassifier,
    request_id: str,
    searcher: WebSearcher | None,
) -> AskResponse:
    """Run `ask` inside its trace (same arguments, returns and raises as `ask`)."""
    started = time.perf_counter()
    user_turns = [turn.content for turn in request.history if turn.role == "user"]
    with span("guardrails.input") as step:
        verdict = await guardrails.check_input(request.question, user_turns, classifier)
        step.update(output=verdict)
    guard_ms = _ms_since(started)
    if verdict in ("injection", "jailbreak"):
        # Log the kind only: the text is attacker-controlled and may be long.
        logger.warning("Input guardrail blocked a question (%s)", verdict)
        raise GuardrailBlockedError(settings.blocked_message)
    if verdict == "off_topic":
        # A fair request we cannot help with: a polite 200 refusal, like "not found".
        return message_response(
            settings.off_topic_messages, request.question, request_id, guard_ms, _ms_since(started)
        )

    if await count_ready_documents(session, user) == 0:
        # Say what is actually wrong instead of "I couldn't find this".
        return message_response(
            settings.empty_index_messages,
            request.question,
            request_id,
            guard_ms,
            _ms_since(started),
        )
    history = [(turn.role, turn.content) for turn in request.history]
    outcome = await answer_question(
        request.question,
        history,
        user.id,
        retrievers,
        llm,
        request_id=request_id,
        guardrails_ms=guard_ms,
        searcher=searcher,
    )
    return outcome.response


def trace_output(response: AskResponse) -> dict[str, object]:
    """Summarise a response for the trace (the answer, not the chunk texts).

    Args:
        response: What the API returns.

    Returns:
        Answer, flags, citation pages and timings.
    """
    return {
        "answer": response.answer,
        "answerable": response.answerable,
        "language": response.language,
        "citations": [f"{c.filename} p.{c.page_start}" for c in response.citations],
        "chunk_count": response.chunk_count,
        "answer_source": response.answer_source,
        "web_queries": response.web_queries,
        "web_sources": [source.url for source in response.web_sources],
        "timings_ms": response.timings_ms.model_dump(),
    }


async def count_ready_documents(session: AsyncSession, user: User) -> int:
    """Count the user's documents that are searchable.

    Args:
        session: Database session.
        user: The owner.

    Returns:
        Documents with status ``ready``.
    """
    statement = select(func.count()).where(
        Document.owner_id == user.id, Document.status == DocumentStatus.READY
    )
    return int(await session.scalar(statement) or 0)


async def answer_question(
    question: str,
    history: Sequence[tuple[str, str]],
    owner_id: uuid.UUID,
    retrievers: Retrievers,
    llm: LLM,
    *,
    request_id: str = "-",
    config: RetrievalConfig | None = None,
    collection: str | None = None,
    guardrails_ms: float = 0.0,
    searcher: WebSearcher | None = None,
) -> AskOutcome:
    """Run the full question-answering pipeline (no database needed).

    Args:
        question: The question as typed.
        history: Earlier ``(role, content)`` turns, oldest first (may be empty).
        owner_id: Whose chunks to search.
        retrievers: Embedders, reranker and Qdrant client.
        llm: The model client.
        request_id: Id of this request, echoed in the response.
        config: Retrieval steps (defaults to the final system).
        collection: Qdrant collection (defaults to the app's).
        guardrails_ms: Time the input checks already took (added to timings).
        searcher: The web search tool's client; None = documents only.

    Returns:
        The response plus the intermediate results.

    Raises:
        UpstreamUnavailableError: If Qdrant or Anthropic stay unavailable (503).
    """
    started = time.perf_counter()
    with span("rewrite", history_turns=len(history)) as step:
        standalone = await rewrite_followup(question, history[-settings.history_max_turns :], llm)
        step.update(output=standalone, rewritten=standalone != question)
    rewrite_ms = _ms_since(started)

    with span("retrieval", input=standalone):
        found = await retrieve(standalone, owner_id, retrievers, config, collection)

    generation_started = time.perf_counter()
    result: GenerationResult | None = None
    with span("generation", chunks=len(found.chunks), web=searcher is not None) as step:
        if searcher is not None:
            # The model decides, through tool calling, whether to search.
            result = await generate_with_tools(standalone, found.chunks, llm, searcher)
            answer = result
        elif found.below_threshold:
            # The documents almost certainly do not hold the answer: refuse
            # without paying for (or waiting on) an LLM call.
            answer = refusal(detect_language(question), "below_threshold")
        else:
            result = await generate(standalone, found.chunks, llm)
            answer = result
        step.update(
            answerable=answer.answerable,
            refusal_reason=answer.refusal_reason,
            cited=[ref.n for ref in answer.citations],
            source=answer.source,
            web_queries=answer.web_queries,
        )
    generation_ms = _ms_since(generation_started)

    guard_started = time.perf_counter()
    with span("guardrails.output") as step:
        answer = _check_leaks(answer)
        step.update(output=answer.refusal_reason or "ok")
    guardrails_ms = round(guardrails_ms + _ms_since(guard_started), 1)

    timings = Timings(
        guardrails=guardrails_ms,
        retrieval=round(
            rewrite_ms + found.timings_ms.get("embed", 0) + found.timings_ms.get("search", 0), 1
        ),
        rerank=found.timings_ms.get("rerank", 0.0),
        generation=round(generation_ms - answer.web_search_ms, 1),
        web_search=answer.web_search_ms,
        total=_ms_since(started),
    )
    response = build_response(answer, found.chunks, timings, request_id)
    return AskOutcome(
        response=response, standalone_question=standalone, retrieval=found, generation=result
    )


def _check_leaks(answer: GenerationResult) -> GenerationResult:
    """Replace an answer that leaks the prompt or a secret with a refusal.

    Args:
        answer: The generated answer.

    Returns:
        The same answer, or a refusal if a leak was found.
    """
    text = f"{answer.answer}\n{answer.general_context or ''}"
    leak = guardrails.check_output(text, leak_markers())
    if leak is None:
        return answer
    # Log the kind of leak only; logging the text would repeat the leak. The
    # log filter adds the request id to the line.
    logger.warning("Output guardrail replaced an answer (%s)", leak)
    # Keep the record of what was searched (the decision itself was fine);
    # the leaked text and its citations go.
    return replace(
        refusal(answer.language, f"leak_{leak}"),
        web_queries=answer.web_queries,
        web_results=answer.web_results,
        web_search_ms=answer.web_search_ms,
    )


def build_response(
    answer: GenerationResult, chunks: list[RetrievedChunk], timings: Timings, request_id: str
) -> AskResponse:
    """Assemble the API response; citations come from chunk and web metadata only.

    Args:
        answer: Generated answer or refusal.
        chunks: The retrieved chunks, numbered from 1 as in the prompt.
        timings: Time per stage.
        request_id: Id of this request.

    Returns:
        The `AskResponse`.
    """
    citations = [
        Citation(
            n=ref.n,
            chunk_id=ref.chunk.chunk_id,
            doc_id=ref.chunk.doc_id,
            filename=ref.chunk.filename,
            page_start=ref.chunk.page_start,
            page_end=ref.chunk.page_end,
            section_path=list(ref.chunk.section_path),
        )
        for ref in answer.citations
    ]
    retrieved = [
        RetrievedChunkOut(
            n=n,
            chunk_id=chunk.chunk_id,
            filename=chunk.filename,
            page_start=chunk.page_start,
            section_path=list(chunk.section_path),
            text=chunk.text,
            similarity=round(chunk.similarity, 4),
            rerank_score=None if chunk.rerank_score is None else round(chunk.rerank_score, 4),
        )
        for n, chunk in enumerate(chunks, start=1)
    ]
    cited_web = set(answer.web_citations)
    web_sources = [
        WebSource(
            n=result.n,
            title=result.title,
            url=result.url,
            snippet=result.content,
            cited=result.n in cited_web,
            suspicious=result.suspicious,
        )
        for result in answer.web_results
    ]
    return AskResponse(
        request_id=request_id,
        answer=answer.answer,
        answerable=answer.answerable,
        language=answer.language,
        citations=citations,
        general_context=answer.general_context,
        chunk_count=len(chunks),
        retrieved_chunks=retrieved,
        answer_source=answer.source if answer.answerable else "none",
        web_searched=bool(answer.web_queries),
        web_queries=list(answer.web_queries),
        web_sources=web_sources,
        timings_ms=timings,
    )


def message_response(
    messages: dict[str, str],
    question: str,
    request_id: str,
    guardrails_ms: float,
    elapsed_ms: float,
) -> AskResponse:
    """Build a not-answerable response with a fixed message and no retrieval.

    Used for off-topic questions and for users with no searchable documents.

    Args:
        messages: The fixed text per language (from settings).
        question: The question; its language picks the text.
        request_id: Id of this request.
        guardrails_ms: Time spent in the input checks.
        elapsed_ms: Time spent so far.

    Returns:
        The response.
    """
    language = detect_language(question)
    return AskResponse(
        request_id=request_id,
        answer=settings.localised(messages, language),
        answerable=False,
        language=language,
        citations=[],
        general_context=None,
        chunk_count=0,
        retrieved_chunks=[],
        timings_ms=Timings(
            guardrails=guardrails_ms, retrieval=0.0, rerank=0.0, generation=0.0, total=elapsed_ms
        ),
    )


def _ms_since(started: float) -> float:
    """Milliseconds since a ``time.perf_counter()`` reading, rounded to 0.1."""
    return round((time.perf_counter() - started) * 1000, 1)
