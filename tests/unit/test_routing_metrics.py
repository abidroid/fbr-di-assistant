"""Unit tests for the routing metrics of the web search agent (evals/metrics.py)."""

import pytest

from evals.metrics import (
    RoutingCase,
    decision_correct,
    expected_search,
    latency_summary,
    outcome_correct,
    routing_accuracy,
)


def case(expected: str, searched: bool, source: str, total: float = 1000.0) -> RoutingCase:
    """Build one routing result."""
    return RoutingCase(
        expected=expected,
        searched=searched,
        answer_source=source,
        total_ms=total,
        web_search_ms=500.0 if searched else 0.0,
    )


def test_only_document_questions_must_not_search() -> None:
    assert expected_search("documents") is False
    assert expected_search("web") is True
    assert expected_search("none") is True  # the web may have it; only a search can tell


def test_decision_and_outcome_are_judged_separately() -> None:
    # Searched correctly but then answered from the documents: right decision, wrong outcome.
    mixed = case("web", searched=True, source="documents")
    assert decision_correct(mixed) is True
    assert outcome_correct(mixed) is False
    # A refusal is the right outcome when neither source has the answer.
    assert outcome_correct(case("none", searched=True, source="none")) is True


def test_routing_accuracy_overall_and_per_route() -> None:
    cases = [
        case("documents", False, "documents"),
        case("documents", True, "web"),  # searched unnecessarily
        case("web", True, "web"),
        case("none", True, "none"),
    ]
    summary = routing_accuracy(cases)
    assert summary["n"] == 4
    assert summary["search_decision"] == pytest.approx(0.75)
    assert summary["outcome"] == pytest.approx(0.75)
    assert summary["per_route"]["documents"] == {"n": 2, "search_decision": 0.5, "outcome": 0.5}
    assert summary["per_route"]["web"]["search_decision"] == 1.0


def test_routing_accuracy_of_nothing_is_undefined() -> None:
    summary = routing_accuracy([])
    assert summary["search_decision"] is None
    assert summary["per_route"]["web"]["n"] == 0


def test_latency_summary_reports_the_extra_time_of_a_search() -> None:
    cases = [
        case("documents", False, "documents", total=1000.0),
        case("documents", False, "documents", total=3000.0),
        case("web", True, "web", total=5000.0),
    ]
    latency = latency_summary(cases)
    assert latency["median_total_ms_no_search"] == 2000.0
    assert latency["median_total_ms_with_search"] == 5000.0
    assert latency["median_extra_ms"] == 3000.0
    assert latency["median_web_search_ms"] == 500.0


def test_latency_summary_without_searches_has_no_extra() -> None:
    latency = latency_summary([case("documents", False, "documents")])
    assert latency["median_extra_ms"] is None
