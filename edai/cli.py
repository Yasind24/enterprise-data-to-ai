"""Command line: python -m edai <command>  (or `edai <command>` after `pip install -e .`)"""
from __future__ import annotations

import argparse
import json
import sys

from .answer import Assistant
from .compiler import compile_metric, lineage
from .semantic import REVIEWS, ReviewError, ReviewState


def _print_answer(a, as_json: bool):
    if as_json:
        print(json.dumps(a.to_dict(), indent=2, default=str))
        return
    print(f"[{a.status}] {a.text}")
    for o in a.options:
        print(f"  - {o['metric']}: {o['description']} = {o['value']}  ({o['source']})")
    for n in a.notes:
        print(f"  note: {n}")
    if a.sql:
        print("\n" + a.sql)
    if a.evidence:
        print("\nCounted:", ", ".join(str(next(iter(e.values()))) for e in a.evidence))


def main(argv=None):
    ap = argparse.ArgumentParser(prog="edai", description="What does 'active customer' mean? A semantic-layer demo.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("extract", help="parse sources/ into semantic/metrics.yaml (proposals)")
    cmp_ = sub.add_parser("compare", help="milestone 1: the three definitions side by side, with counts")
    cmp_.add_argument("--engine", default="sqlite", choices=["sqlite", "duckdb"])
    p = sub.add_parser("ask", help="ask a question")
    p.add_argument("question")
    p.add_argument("--interpreter", default="rules", choices=["rules", "claude-code", "ollama"])
    p.add_argument("--model", help="model for claude-code (e.g. sonnet) or ollama (e.g. qwen2.5:7b)")
    p.add_argument("--json", action="store_true")
    p.add_argument("--engine", default="sqlite", choices=["sqlite", "duckdb"])
    r = sub.add_parser("review", help="approve or revoke a definition (saved to semantic/reviews.json)")
    r.add_argument("action", choices=["status", "approve", "revoke"])
    r.add_argument("--term", default="active_customer")
    r.add_argument("--metric")
    r.add_argument("--reviewer", default="")
    r.add_argument("--note", default="")
    l = sub.add_parser("lineage", help="lineage of a metric")
    l.add_argument("metric")
    l.add_argument("--domain", choices=["electric", "gas"])
    s = sub.add_parser("sql", help="print the SQL a metric compiles to")
    s.add_argument("metric")
    s.add_argument("--domain", choices=["electric", "gas"])
    s.add_argument("--dialect", default="sqlite", choices=["sqlite", "duckdb", "bigquery"])
    lk = sub.add_parser("lookml", help="export the semantic model as LookML (approved = visible, proposals hidden)")
    lk.add_argument("--reviews", default=str(REVIEWS), help="review state to export (default semantic/reviews.json)")
    lk.add_argument("--out", default="lookml")
    v = sub.add_parser("serve", help="run the local web app")
    v.add_argument("--port", type=int, default=8765)
    v.add_argument("--host", default="127.0.0.1")
    v.add_argument("--engine", default="sqlite", choices=["sqlite", "duckdb"])
    v.add_argument("--persist", action="store_true", help="save review decisions to semantic/reviews.json")
    v.add_argument("--interpreter", action="append", default=None,
                   help="enable an interpreter in the UI (rules always on): claude-code, ollama")
    a = ap.parse_args(argv)

    if a.cmd == "extract":
        from .extract import extract, write
        m = extract()
        print(f"wrote {write(m)}: {', '.join(m)} (all proposed)")
    elif a.cmd == "compare":
        rows = Assistant(ReviewState.load(), engine=a.engine).compare()
        w = max(len(r["source_object"]) for r in rows)
        for r in rows:
            print(f"{r['source_object']:<{w}}  {r['value']:>2}  {r['description']}  [{r['status']}]")
            print(f"{'':<{w}}      counted: {', '.join(r['counted'])}")
    elif a.cmd == "ask":
        kw = {"model": a.model} if a.model else {}
        _print_answer(Assistant(ReviewState.load(), engine=a.engine).ask(a.question, a.interpreter, **kw), a.json)
    elif a.cmd == "review":
        asst = Assistant(ReviewState.load())
        m = asst.model
        try:
            if a.action == "approve":
                if not a.metric:
                    sys.exit("--metric is required")
                m.approve(a.term, a.metric, a.reviewer, a.note)
                m.reviews.save(REVIEWS)
            elif a.action == "revoke":
                m.revoke(a.term, a.reviewer, a.note)
                m.reviews.save(REVIEWS)
        except ReviewError as e:
            sys.exit(f"error: {e}")
        print(json.dumps({"approved": m.reviews.approved, "log": m.reviews.log[-5:]}, indent=2))
    elif a.cmd in ("lineage", "sql"):
        asst = Assistant(ReviewState.load())
        metric = asst.model.metric(a.metric)
        where = {"domain": a.domain} if a.domain else None
        if a.cmd == "sql":
            print(compile_metric(metric, where, a.dialect).sql)
        else:
            for st in lineage(metric, where, asst.model.dataset):
                print(f"{st['step']:>16}  {st['label']}\n{'':>16}  {st['detail']}")
    elif a.cmd == "lookml":
        from pathlib import Path

        from .lookml import export
        from .semantic import SemanticModel
        for p in export(SemanticModel(ReviewState.load(Path(a.reviews))), Path(a.out)):
            print(f"wrote {p}")
    elif a.cmd == "serve":
        from .server import serve
        interps = ["rules"] + [i for i in (a.interpreter or []) if i != "rules"]
        serve(a.host, a.port, a.persist, tuple(interps), a.engine)


if __name__ == "__main__":
    main()
