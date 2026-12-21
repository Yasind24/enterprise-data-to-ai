import re

import pytest
import yaml

from edai import ROOT
from edai.answer import Assistant
from edai.lookml import model_file, view
from edai.semantic import ReviewState, SemanticModel

duckdb = pytest.importorskip("duckdb")
DOMAINS = [None, "electric", "gas"]


@pytest.fixture(scope="module")
def engines():
    return Assistant(ReviewState(), engine="sqlite"), Assistant(ReviewState(), engine="duckdb")


@pytest.mark.parametrize("metric", ["active_accounts", "active_service_points", "active_non_test_accounts"])
@pytest.mark.parametrize("domain", DOMAINS)
def test_duckdb_matches_sqlite(engines, metric, domain):
    lite, duck = engines
    v1, e1, _ = lite.count(metric, domain)
    v2, e2, sql = duck.count(metric, domain)
    assert v1 == v2
    key = "account_id" if "account" in metric else "service_point_id"
    assert [r[key] for r in e1] == [r[key] for r in e2]
    if "test" in metric:
        assert "is_test_account = FALSE" in sql  # real boolean column in DuckDB


def test_every_eval_answer_is_engine_independent():
    cases = yaml.safe_load((ROOT / "evaluation" / "questions.yaml").read_text())["cases"]
    for c in cases:
        out = []
        for engine in ("sqlite", "duckdb"):
            a = Assistant(ReviewState(), engine=engine)
            if c["state"] == "approved_C":
                a.model.approve("active_customer", "active_non_test_accounts", "t")
            elif c["state"] == "approved_B":
                a.model.approve("active_customer", "active_service_points", "t")
            r = a.ask(c["q"])
            out.append((r.status, r.value, r.metric))
        assert out[0] == out[1], c["id"]


def _measures(text: str) -> dict:
    blocks = re.findall(r"  measure: (\w+) \{\n(.*?)\n  \}", text, re.S)
    return {name: body for name, body in blocks}


def test_lookml_hides_unapproved_proposals():
    m = _measures(view(SemanticModel(ReviewState())))
    assert set(m) == {"active_accounts", "active_service_points", "active_non_test_accounts"}
    assert all("hidden: yes" in b for b in m.values())


def test_lookml_shows_only_the_approved_measure():
    model = SemanticModel(ReviewState())
    model.approve("active_customer", "active_non_test_accounts", "Reviewer")
    m = _measures(view(model))
    assert "hidden: yes" not in m["active_non_test_accounts"]
    assert 'label: "Active customers"' in m["active_non_test_accounts"]
    assert 'is_test_account: "no"' in m["active_non_test_accounts"]
    assert "by Reviewer" in m["active_non_test_accounts"]
    assert all("hidden: yes" in m[k] for k in ("active_accounts", "active_service_points"))


def test_lookml_is_balanced():
    for text in (view(SemanticModel(ReviewState())), model_file(SemanticModel(ReviewState()))):
        assert text.count("{") == text.count("}")
        assert text.count("[") == text.count("]")


def test_committed_lookml_is_current():
    model = SemanticModel(ReviewState.load(ROOT / "semantic" / "reviews.example.json"))
    assert (ROOT / "lookml" / "views" / "service_points.view.lkml").read_text() == view(model)


def test_lookml_parses_and_preserves_meaning():
    """Parse the exported LookML with an independent parser, rebuild each measure's SQL the way Looker would
    (count distinct of the field, filters as WHERE), run it on DuckDB, and compare with the semantic layer."""
    lkml = pytest.importorskip("lkml")
    model = SemanticModel(ReviewState.load(ROOT / "semantic" / "reviews.example.json"))
    parsed = lkml.load(view(model))["views"][0]
    types = {d["name"]: d["type"] for d in parsed["dimensions"]}
    duck = Assistant(ReviewState(), engine="duckdb")
    for m in parsed["measures"]:
        assert m["type"] == "count_distinct"
        field = re.fullmatch(r"\$\{(\w+)\}", m["sql"])[1]
        conds = []
        for f in m["filters__all"][0]:
            (k, v), = f.items()
            conds.append(f"{k} = {'TRUE' if v == 'yes' else 'FALSE'}" if types[k] == "yesno" else f"{k} = '{v}'")
        got = duck.wh.scalar(f"SELECT COUNT(DISTINCT {field}) FROM service_points WHERE {' AND '.join(conds)}")
        assert got == duck.count(m["name"])[0], m["name"]
        assert ("hidden" in m) == (m["name"] != "active_non_test_accounts")
