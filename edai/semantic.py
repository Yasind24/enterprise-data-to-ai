"""The semantic model: dataset, metrics, glossary, and the review state that decides which definitions count.

Metric definitions come from `semantic/metrics.yaml` (extracted from the sources). Review decisions live in a
separate state file so that the generated model and the human decisions never overwrite each other.

A business term such as "active customer" stays *unresolved* until a reviewer approves one candidate. Until
then the assistant must ask which meaning is intended, not pick one.
"""
from __future__ import annotations

import copy
import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import yaml

from . import ROOT

MODEL = ROOT / "semantic" / "model.yaml"
METRICS = ROOT / "semantic" / "metrics.yaml"
REVIEWS = ROOT / "semantic" / "reviews.json"


class ReviewError(ValueError):
    pass


@dataclass
class ReviewState:
    """Approvals per business term plus an append-only log of every decision."""
    approved: dict[str, str] = field(default_factory=dict)  # term -> metric name
    log: list[dict] = field(default_factory=list)

    @classmethod
    def load(cls, path: Path | None = REVIEWS) -> "ReviewState":
        if path is None or not Path(path).exists():
            return cls()
        d = json.loads(Path(path).read_text())
        return cls(approved=d.get("approved", {}), log=d.get("log", []))

    def save(self, path: Path = REVIEWS) -> None:
        Path(path).write_text(json.dumps({"approved": self.approved, "log": self.log}, indent=2) + "\n")


class SemanticModel:
    def __init__(self, reviews: ReviewState | None = None, model_path: Path = MODEL, metrics_path: Path = METRICS):
        m = yaml.safe_load(Path(model_path).read_text())
        self.dataset = m["dataset"]
        self.dimensions = m.get("dimensions", {})
        self.glossary = m.get("glossary", {})
        self.unavailable = m.get("unavailable", {})
        self._metrics = yaml.safe_load(Path(metrics_path).read_text())["metrics"]
        self.reviews = reviews if reviews is not None else ReviewState()

    # -- metrics ---------------------------------------------------------------------------------------------
    @property
    def metric_names(self) -> list[str]:
        return list(self._metrics)

    def metric(self, name: str) -> dict:
        if name not in self._metrics:
            raise KeyError(f"unknown metric {name!r}; known: {', '.join(self._metrics)}")
        d = copy.deepcopy(self._metrics[name])
        d["name"] = name
        terms = [t for t, mname in self.reviews.approved.items() if mname == name]
        d["status"] = "approved" if terms else "proposed"
        d["approved_for"] = terms
        return d

    def metrics(self) -> list[dict]:
        return [self.metric(n) for n in self._metrics]

    # -- glossary --------------------------------------------------------------------------------------------
    def term(self, term: str) -> dict:
        t = copy.deepcopy(self.glossary[term])
        t["name"] = term
        t["approved_metric"] = self.reviews.approved.get(term)
        return t

    def resolve(self, term: str) -> str | None:
        """The approved metric for a business term, or None while it is still unresolved."""
        return self.reviews.approved.get(term)

    # -- review workflow -------------------------------------------------------------------------------------
    def _record(self, action: str, term: str, metric: str | None, reviewer: str, note: str) -> dict:
        if not reviewer.strip():
            raise ReviewError("a review needs a named reviewer")
        entry = {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "action": action, "term": term,
                 "metric": metric, "reviewer": reviewer.strip(), "note": note.strip()}
        self.reviews.log.append(entry)
        return entry

    def approve(self, term: str, metric: str, reviewer: str, note: str = "") -> dict:
        if term not in self.glossary:
            raise ReviewError(f"unknown business term {term!r}")
        if metric not in self.glossary[term]["candidates"]:
            raise ReviewError(f"{metric!r} is not a candidate for {term!r}")
        entry = self._record("approve", term, metric, reviewer, note)
        self.reviews.approved[term] = metric
        return entry

    def revoke(self, term: str, reviewer: str, note: str = "") -> dict:
        if term not in self.reviews.approved:
            raise ReviewError(f"{term!r} has no approved definition")
        entry = self._record("revoke", term, self.reviews.approved.pop(term), reviewer, note)
        return entry

    def catalog(self) -> dict:
        """Everything an interpreter (rules or a model) may choose from. No data values."""
        return {
            "dataset": {"name": self.dataset["name"], "grain": self.dataset["grain"],
                        "fields": {k: v["description"] for k, v in self.dataset["fields"].items()}},
            "metrics": {m["name"]: {"description": m["description"], "grain": m["grain"], "status": m["status"]}
                        for m in self.metrics()},
            "terms": {k: {"label": v["label"], "synonyms": v["synonyms"], "candidates": v["candidates"],
                          "approved_metric": self.resolve(k)} for k, v in self.glossary.items()},
            "dimensions": {k: v["values"] for k, v in self.dimensions.items()},
            "unavailable": {k: {"reason": v["reason"], "keywords": v["keywords"]} for k, v in self.unavailable.items()},
        }
