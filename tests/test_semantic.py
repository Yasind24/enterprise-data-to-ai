import pytest

from edai.answer import Assistant
from edai.compiler import compile_metric
from edai.extract import extract
from edai.interpret import InterpreterError, validate
from edai.semantic import ReviewError, ReviewState, SemanticModel


@pytest.fixture
def a():
    return Assistant(ReviewState())


def test_extraction_matches_committed_model():
    """semantic/metrics.yaml must be exactly what the extractor produces from sources/."""
    assert extract() == SemanticModel()._metrics


def test_milestone_counts(a):
    counts = {r["metric"]: r["value"] for r in a.compare()}
    assert counts == {"active_service_points": 4, "active_accounts": 3, "active_non_test_accounts": 2}
    assert all(r["status"] == "proposed" for r in a.compare())


@pytest.mark.parametrize("metric,domain,value", [
    ("active_service_points", "electric", 3), ("active_service_points", "gas", 1),
    ("active_accounts", "electric", 3), ("active_accounts", "gas", 1),
    ("active_non_test_accounts", "electric", 2), ("active_non_test_accounts", "gas", 1)])
def test_domain_counts(a, metric, domain, value):
    assert a.count(metric, domain)[0] == value


def test_bigquery_sql_uses_boolean_literals():
    m = SemanticModel().metric("active_non_test_accounts")
    assert "is_test_account = FALSE" in compile_metric(m, dialect="bigquery").sql
    assert "is_test_account = 0" in compile_metric(m).sql


def test_sql_quotes_values():
    m = SemanticModel().metric("active_accounts")
    assert "domain = 'o''brien'" in compile_metric(m, {"domain": "o'brien"}).sql


def test_review_requires_reviewer_and_candidate():
    m = SemanticModel(ReviewState())
    with pytest.raises(ReviewError):
        m.approve("active_customer", "active_accounts", reviewer=" ")
    with pytest.raises(ReviewError):
        m.approve("active_customer", "nope", reviewer="R")
    with pytest.raises(ReviewError):
        m.revoke("active_customer", reviewer="R")


def test_approve_then_revoke_changes_answer(a):
    q = "How many active customers do we have?"
    assert a.ask(q).status == "clarify"
    a.model.approve("active_customer", "active_non_test_accounts", "R", "test")
    ans = a.ask(q)
    assert (ans.status, ans.value, ans.metric_status) == ("answered", 2, "approved")
    a.model.revoke("active_customer", "R")
    assert a.ask(q).status == "clarify"
    assert [e["action"] for e in a.model.reviews.log] == ["approve", "revoke"]


def test_cross_domain_accounts_are_not_summed(a):
    ans = a.ask("How many active accounts?")
    assert ans.value == 3
    assert any("would give 4" in n for n in ans.notes)


def test_evidence_matches_value(a):
    ans = a.ask("How many active service points?")
    assert len(ans.evidence) == ans.value


@pytest.mark.parametrize("bad", [
    {"kind": "answer"}, {"kind": "count", "grain": "household"}, {"kind": "count", "domain": "water"},
    {"kind": "unavailable", "topic": "secrets"}, {"kind": "count", "exclude_test": "yes"}, "not a dict"])
def test_validate_rejects_bad_intents(bad):
    with pytest.raises(InterpreterError):
        validate(bad, SemanticModel().catalog())


def test_model_interpreter_cannot_inject_numbers(a, monkeypatch):
    """Whatever a model returns, only the intent fields survive; values come from SQL."""
    import edai.interpret as it
    monkeypatch.setitem(it.INTERPRETERS, "ollama", lambda q, c, **kw: {
        "kind": "count", "term": None, "grain": "account", "exclude_test": None, "domain": None, "value": 999})
    ans = a.ask("anything", "ollama")
    assert ans.value == 3 and ans.intent.get("value") is None


def test_invalid_model_output_becomes_limitation(a, monkeypatch):
    import edai.interpret as it
    monkeypatch.setitem(it.INTERPRETERS, "ollama", lambda q, c, **kw: {"kind": "count", "domain": "water"})
    assert a.ask("anything", "ollama").status == "limitation"
