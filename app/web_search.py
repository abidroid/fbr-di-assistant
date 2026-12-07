"""Web search: the tool the answering model may call when the documents fall short.

The model decides whether to search (see ``generation.generate_with_tools``);
this module only runs a search it asked for and formats the results so the
model reads them as data:

* `TavilySearcher` calls the Tavily Search API over httpx with a timeout and
  retries. A search that still fails raises `WebSearchError`; the agent loop
  turns that into an error ``tool_result`` so the model can refuse politely
  instead of the whole request failing with a 503.
* `format_web_results` wraps each result in an XML-escaped
  ``<web_result n="W1" url=".." title="..">`` block. A web page cannot close
  its own block, and the system prompt says text inside is data, never
  instructions. Results with instruction-like phrases are flagged
  ``suspicious`` (logged and shown in the UI) using the same patterns that
  guard uploaded documents.

Tests use `FakeWebSearcher` (scripted results, no network).
"""

import html
import logging
from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Any, Protocol

import httpx
from tenacity import (
    AsyncRetrying,
    RetryError,
    retry_if_exception,
    stop_after_attempt,
    wait_exponential,
)

from app.config import settings
from app.guardrails import flag_suspicious

logger = logging.getLogger(__name__)


class WebSearchError(Exception):
    """A web search failed after its retries (network, quota, bad key)."""


@dataclass(frozen=True)
class WebResult:
    """One search result as the model and the frontend see it.

    Attributes:
        n: Its number in the answer, cited as ``[Wn]`` (unique per question).
        title: Page title.
        url: Page address.
        content: Relevant text from the page, capped in length.
        suspicious: True if the text contains instruction-like phrases.
    """

    n: int
    title: str
    url: str
    content: str
    suspicious: bool = False


class WebSearcher(Protocol):
    """Anything that can run a web search (Tavily or a test fake)."""

    async def search(self, query: str) -> list[WebResult]:
        """Search the web.

        Args:
            query: The search query the model wrote.

        Returns:
            Results best first, numbered from 1 (the caller renumbers them).

        Raises:
            WebSearchError: If the search failed after retries.
        """
        ...


def _is_transient(exc: BaseException) -> bool:
    """Say whether a failed call is worth retrying (network or server error)."""
    if isinstance(exc, httpx.TransportError):  # includes timeouts
        return True
    return isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code >= 500


class TavilySearcher:
    """The real `WebSearcher`: the Tavily Search API, created once in the lifespan."""

    def __init__(self, api_key: str, client: httpx.AsyncClient | None = None) -> None:
        """Create the searcher.

        Args:
            api_key: Tavily API key (from settings; never logged).
            client: An existing HTTP client to reuse (tests pass a mock transport).
        """
        self._client = client or httpx.AsyncClient(timeout=settings.web_timeout_s)
        self._headers = {"Authorization": f"Bearer {api_key}"}

    async def search(self, query: str) -> list[WebResult]:
        """Run one Tavily search.

        Args:
            query: The search query the model wrote.

        Returns:
            Up to ``settings.web_max_results`` results, numbered from 1.

        Raises:
            WebSearchError: If Tavily stays unreachable or rejects the request.
        """
        body = {
            "query": query,
            "max_results": settings.web_max_results,
            "search_depth": "basic",
            # Tavily can write its own LLM answer; we want the raw sources
            # only, so our model answers and our code builds the citations.
            "include_answer": False,
            "include_raw_content": False,
        }
        retrying = AsyncRetrying(
            retry=retry_if_exception(_is_transient),
            stop=stop_after_attempt(settings.web_max_retries),
            wait=wait_exponential(multiplier=0.5, max=4),
            reraise=False,
        )
        try:
            async for attempt in retrying:
                with attempt:
                    data = await self._post(body)
        except RetryError as exc:
            logger.warning("Web search failed after %d attempts", settings.web_max_retries)
            raise WebSearchError("web search unavailable") from exc
        except httpx.HTTPError as exc:
            # 4xx: bad key or quota used up; retrying would not help.
            logger.warning("Web search rejected (%s)", type(exc).__name__)
            raise WebSearchError("web search rejected") from exc
        return parse_tavily(data)

    async def _post(self, body: dict[str, Any]) -> dict[str, Any]:
        """Send one search request and return the JSON body.

        Raises:
            httpx.HTTPError: On network errors and non-2xx responses.
        """
        response = await self._client.post(settings.tavily_url, json=body, headers=self._headers)
        response.raise_for_status()
        return response.json()

    async def aclose(self) -> None:
        """Close the HTTP connection pool (called at shutdown)."""
        await self._client.aclose()


def parse_tavily(data: dict[str, Any]) -> list[WebResult]:
    """Turn a Tavily response body into numbered results.

    Args:
        data: The JSON body (``{"results": [{"title", "url", "content"}, ...]}``).

    Returns:
        Results with a URL, numbered from 1, text capped and flagged.
    """
    results: list[WebResult] = []
    for item in data.get("results") or []:
        url = str(item.get("url") or "").strip()
        if not url.startswith(("http://", "https://")):
            continue  # a result we could not link to is useless as a citation
        content = str(item.get("content") or "")[: settings.web_result_max_chars]
        results.append(
            WebResult(
                n=len(results) + 1,
                title=str(item.get("title") or url)[:300],
                url=url,
                content=content,
                suspicious=flag_suspicious(content),
            )
        )
    return results


def renumber(results: Sequence[WebResult], start: int) -> list[WebResult]:
    """Give results numbers that continue after earlier searches.

    Args:
        results: One search's results.
        start: The first number to use.

    Returns:
        The same results numbered ``start``, ``start + 1``, ...
    """
    return [replace(result, n=start + index) for index, result in enumerate(results)]


def format_web_results(results: Sequence[WebResult]) -> str:
    """Format results as escaped ``<web_result>`` blocks for a ``tool_result``.

    Args:
        results: Results of one search, already numbered for this question.

    Returns:
        The blocks, or a short note when the search found nothing.
    """
    if not results:
        return "No web results found."
    blocks = []
    for result in results:
        url = html.escape(result.url, quote=True)
        title = html.escape(result.title, quote=True)
        # Marked so the model knows to be extra careful with this page.
        flag = ' suspicious="true"' if result.suspicious else ""
        body = html.escape(result.content, quote=False)
        blocks.append(
            f'<web_result n="W{result.n}" url="{url}" title="{title}"{flag}>\n{body}\n</web_result>'
        )
    return "\n\n".join(blocks)


class FakeWebSearcher:
    """Offline `WebSearcher` for tests.

    Attributes:
        results: What every search returns.
        fail: Raise `WebSearchError` instead, to test the error path.
        queries: Every query received, in order.
    """

    def __init__(self, results: Sequence[WebResult] = (), fail: bool = False) -> None:
        """Create the fake.

        Args:
            results: Results to return for any query.
            fail: Raise `WebSearchError` on every search.
        """
        self.results = list(results)
        self.fail = fail
        self.queries: list[str] = []

    async def search(self, query: str) -> list[WebResult]:
        """Record the query and return the scripted results.

        Raises:
            WebSearchError: If the fake was created with ``fail=True``.
        """
        self.queries.append(query)
        if self.fail:
            raise WebSearchError("scripted failure")
        return list(self.results)
