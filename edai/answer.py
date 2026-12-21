"""Answer a question from the semantic model: interpret, resolve the definition, route, compute, explain.

Orchestration follows the cross-domain pattern in case-studies/databricks-enterprise-data.md, in miniature:

    supervisor ── electric_agent  (owns electric service points)
               └─ gas_agent       (owns gas service points)

A single-domain question is routed to that domain's agent. A cross-domain question at account grain is NOT
answered by adding the domain agents' counts, because an account can hold both an electric and a gas service
point; the supervisor shows the domain slices for context and computes the total once, across domains, through
the semantic layer. That double-count is the classic failure the demo makes visible.

All three "agents" here are deterministic code. They show the routing and composition logic; a model is used
only (and optionally) to interpret the question.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

from .compiler import compile_metric, lineage
from .interpret import InterpreterError, interpret
from .semantic import ReviewState, SemanticModel
from .warehouse import Warehouse, open_warehouse

# What actually ran, so no answer can be mistaken for a live platform connector.
EXECUTION = {"data": "data/service_points.csv (synthetic)", "source_artifacts": "simulated",
             "bigquery": "SQL generated only; not executed"}

GRAIN_WORD = {"account": "accounts", "service_point": "service points"}


@dataclass
class Answer:
    question: str
    status: str                      # answered | clarify | limitation
    text: str
    interpreter: str
    intent: dict | None = None
    value: int | None = None
    metric: str | None = None
    metric_status: str | None = None  # approved | proposed
    definition: str | None = None
    domain: str | None = None
    sql: str | None = None
    evidence: list = field(default_factory=list)
    lineage: list = field(default_factory=list)
    trace: list = field(default_factory=list)
    options: list = field(default_factory=list)
    notes: list = field(default_factory=list)
    execution: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


class Assistant:
    def __init__(self, reviews: ReviewState | None = None, warehouse: Warehouse | None = None, engine: str = "sqlite"):
        self.model = SemanticModel(reviews=reviews)
        self.wh = warehouse or open_warehouse(engine)
        self.execution = {"engine": self.wh.label, **EXECUTION}

    # -- deterministic building blocks -----------------------------------------------------------------------
    def count(self, metric_name: str, domain: str | None = None) -> tuple[int, list, str]:
        m = self.model.metric(metric_name)
        c = compile_metric(m, {"domain": domain} if domain else None, self.wh.dialect)
        return self.wh.scalar(c.sql), self.wh.rows(c.evidence_sql), c.sql

    def compare(self) -> list[dict]:
        """Milestone 1: every proposed definition side by side, with its count and the rows it counts."""
        out = []
        for m in self.model.metrics():
            value, evidence, sql = self.count(m["name"])
            out.append({"metric": m["name"], "label": m["label"], "source": m["source"],
                        "source_type": m["source_type"], "source_object": m["source_object"],
                        "expression": m["expression"], "description": m["description"], "grain": m["grain"],
                        "filters": m["filters"], "status": m["status"], "value": value, "sql": sql,
                        "counted": [e[m["field"]] for e in evidence]})
        return out

    # -- resolution ------------------------------------------------------------------------------------------
    def _metric_for(self, grain: str, exclude_test: bool | None) -> str | None:
        for m in self.model.metrics():
            has_test = any(f[0] == "is_test_account" for f in m["filters"])
            if m["grain"] == grain and has_test == bool(exclude_test):
                return m["name"]
        return None

    def _resolve(self, intent: dict) -> tuple[str | None, list[str], list[str]]:
        """-> (metric or None, remaining candidates, notes)"""
        notes = []
        if intent["grain"]:
            name = self._metric_for(intent["grain"], intent["exclude_test"])
            if name is None:
                return None, [], [f"No metric counts {GRAIN_WORD[intent['grain']]} with that test-account rule."]
            if intent["grain"] == "service_point" and intent["exclude_test"]:
                notes.append("Service-point count with test accounts excluded is not a defined metric.")
            return name, [name], notes
        term = self.model.term(intent["term"])
        candidates = list(term["candidates"])
        if intent["exclude_test"] is not None:
            candidates = [c for c in candidates
                          if any(f[0] == "is_test_account" for f in self.model.metric(c)["filters"])
                          == intent["exclude_test"]]
        approved = term["approved_metric"]
        if approved and approved in candidates:
            return approved, candidates, notes
        if approved and approved not in candidates:
            notes.append(f"Your wording differs from the approved definition of {term['label']!r} "
                         f"({approved}).")
        if len(candidates) == 1:
            if not approved:
                notes.append(f"{term['label']!r} has no approved definition yet; your wording matches only one "
                             "proposal, so this answer uses that proposal.")
            return candidates[0], candidates, notes
        return None, candidates, notes

    # -- the pipeline ----------------------------------------------------------------------------------------
    def ask(self, question: str, interpreter: str = "rules", **kw) -> Answer:
        ans = self._ask(question, interpreter, **kw)
        ans.execution = dict(self.execution)
        return ans

    def _ask(self, question: str, interpreter: str = "rules", **kw) -> Answer:
        catalog = self.model.catalog()
        trace = [{"agent": "supervisor", "action": f"interpret question ({interpreter})"}]
        try:
            intent = interpret(question, catalog, interpreter, **kw)
        except (InterpreterError, ValueError) as e:
            return Answer(question, "limitation", f"I could not interpret the question safely: {e}", interpreter,
                          trace=trace + [{"agent": "supervisor", "action": "stop: invalid intent"}])
        trace.append({"agent": "supervisor", "action": "intent", "detail": intent})

        if intent["kind"] == "unavailable":
            reason = catalog["unavailable"][intent["topic"]]["reason"]
            return Answer(question, "limitation", f"I can't answer that: {reason} I can count active accounts "
                          "and service points, by electric or gas.", interpreter, intent, trace=trace,
                          notes=[f"unavailable: {intent['topic']}"])
        if intent["kind"] == "unsupported":
            return Answer(question, "limitation", f"That is outside what this model defines. {intent['reason'] or ''}"
                          .strip() + " I can count active accounts and service points, by electric or gas.",
                          interpreter, intent, trace=trace)

        name, candidates, notes = self._resolve(intent)
        if name is None:
            term = self.model.term(intent["term"]) if intent["term"] else None
            options = []
            for c in candidates:
                v, _, _ = self.count(c, intent["domain"])
                m = self.model.metric(c)
                options.append({"metric": c, "description": m["description"], "source": m["source_object"],
                                "value": v})
            label = term["label"] if term else "That"
            text = (f"{label!r} has more than one definition in use, and none is approved yet. "
                    f"{term['question'] if term else ''} The candidates give: "
                    + "; ".join(f"{o['description'].lower()} = {o['value']}" for o in options) + ".")
            trace.append({"agent": "supervisor", "action": "clarify", "detail": [o["metric"] for o in options]})
            return Answer(question, "clarify", text, interpreter, intent, domain=intent["domain"], trace=trace,
                          options=options, notes=notes)

        metric = self.model.metric(name)
        domain = intent["domain"]
        if domain:
            agent = self.model.dimensions["domain"]["owner_agent"][domain]
            trace.append({"agent": "supervisor", "action": f"route to {agent}"})
            value, evidence, sql = self.count(name, domain)
            trace.append({"agent": agent, "action": f"{name} where domain = {domain!r}", "detail": value})
        else:
            slices = {}
            for d, agent in self.model.dimensions["domain"]["owner_agent"].items():
                v, _, _ = self.count(name, d)
                slices[d] = v
                trace.append({"agent": agent, "action": f"{name} where domain = {d!r}", "detail": v})
            value, evidence, sql = self.count(name)
            naive = sum(slices.values())
            trace.append({"agent": "supervisor", "action": f"{name} across domains (one query, distinct "
                          f"{metric['field']})", "detail": value})
            if naive != value:
                both = [e[metric["field"]] for e in evidence if "," in (e.get("service_points") or "")]
                notes.append(f"Adding the electric ({slices['electric']}) and gas ({slices['gas']}) answers would "
                             f"give {naive}: {', '.join(both)} hold{'s' if len(both) == 1 else ''} both, so the "
                             f"total is computed once across domains.")
        status = metric["status"]
        where = f", counting {domain} service points only" if domain else ", across electric and gas"
        review = ("This is the approved definition." if status == "approved" else
                  f"This definition is an unreviewed proposal extracted from {metric['source_object']}.")
        text = f"{value}: {metric['description'].lower()}{where}. {review}"
        return Answer(question, "answered", text, interpreter, intent, value=value, metric=name,
                      metric_status=status, definition=metric["description"], domain=domain, sql=sql,
                      evidence=evidence, trace=trace, notes=notes,
                      lineage=lineage(metric, {"domain": domain} if domain else None, self.model.dataset,
                                      self.wh.dialect))
