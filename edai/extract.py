"""Extract proposed metric definitions from the (simulated) source artifacts.

Each parser reads one artifact format and returns the same neutral shape:

    {name, label, source, source_type, expression, grain, measure, field, filters}

Filters are (field, op, value) triples. The parsers are deliberately small: they understand the patterns
used in this demo, and fail loudly on anything else rather than guess.
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

import yaml

from . import ROOT

SOURCES = ROOT / "sources"
METRICS = ROOT / "semantic" / "metrics.yaml"

GRAIN = {"account_id": "account", "service_point_id": "service_point"}


class ExtractionError(ValueError):
    pass


def _literal(v: str):
    v = v.strip().strip("'\"")
    return {"true": True, "false": False}.get(v.lower(), v)


def parse_tableau(path: Path) -> dict:
    root = ET.parse(path).getroot()
    col = root.find(".//column/calculation/..")
    if col is None:
        raise ExtractionError(f"{path.name}: no calculated field found")
    formula = col.find("calculation").get("formula")
    m = re.fullmatch(r"COUNTD\(IF (.+) THEN \[(\w+)\] END\)", formula.strip())
    if not m:
        raise ExtractionError(f"{path.name}: unsupported formula {formula!r}")
    conds, field = m.groups()
    filters = []
    for c in re.split(r"\s+AND\s+", conds):
        cm = re.fullmatch(r"\[(\w+)\]\s*(=|!=)\s*(.+)", c.strip())
        if not cm:
            raise ExtractionError(f"{path.name}: unsupported condition {c!r}")
        filters.append([cm[1], cm[2], _literal(cm[3])])
    return {"label": col.get("caption"), "source": f"sources/{path.name}", "source_type": "Tableau calculated field",
            "source_object": f"{root.get('name')} / {col.get('caption')}", "expression": formula,
            "measure": "count_distinct", "field": field, "filters": filters}


def parse_dax(path: Path) -> dict:
    text = "\n".join(l for l in path.read_text().splitlines() if not l.strip().startswith("//"))
    m = re.search(r"^\s*(.+?)\s*=\s*CALCULATE\s*\(\s*DISTINCTCOUNT\s*\(\s*(\w+)\[(\w+)\]\s*\)\s*,(.+)\)\s*$",
                  text, re.S | re.M)
    if not m:
        raise ExtractionError(f"{path.name}: unsupported measure")
    label, table, field, rest = m.groups()
    filters = []
    for c in rest.split(","):
        cm = re.fullmatch(r"\s*\w+\[(\w+)\]\s*(=|<>)\s*(.+?)\s*", c)
        if not cm:
            raise ExtractionError(f"{path.name}: unsupported filter {c!r}")
        filters.append([cm[1], "!=" if cm[2] == "<>" else "=", _literal(cm[3])])
    report = re.search(r"Report:\s*(.+)", path.read_text())
    return {"label": label, "source": f"sources/{path.name}", "source_type": "Power BI measure",
            "source_object": f"{report[1].strip() if report else table} / {label}",
            "expression": " ".join(text.split()), "measure": "count_distinct", "field": field, "filters": filters}


def parse_sql_view(path: Path) -> dict:
    text = "\n".join(l for l in path.read_text().splitlines() if not l.strip().startswith("--"))
    m = re.search(r"CREATE VIEW\s+([\w.]+)\s+AS\s+SELECT\s+COUNT\(DISTINCT\s+(\w+)\)\s+AS\s+(\w+)\s+FROM\s+(\w+)"
                  r"\s+WHERE\s+(.+?);", text, re.S | re.I)
    if not m:
        raise ExtractionError(f"{path.name}: unsupported view")
    view, field, alias, _table, where = m.groups()
    filters = []
    for c in re.split(r"\s+AND\s+", where.strip(), flags=re.I):
        cm = re.fullmatch(r"(\w+)\s*(=|!=|<>)\s*(.+)", c.strip())
        if not cm:
            raise ExtractionError(f"{path.name}: unsupported condition {c!r}")
        filters.append([cm[1], "!=" if cm[2] == "<>" else "=", _literal(cm[3])])
    return {"label": alias.replace("_", " ").title(), "source": f"sources/{path.name}", "source_type": "Warehouse view",
            "source_object": view, "expression": " ".join(text.split()), "measure": "count_distinct",
            "field": field, "filters": filters}


PARSERS = {".xml": parse_tableau, ".dax": parse_dax, ".sql": parse_sql_view}

# The extractor proposes names from grain and filters; a human reviews them.
def _name(d: dict) -> str:
    grain = GRAIN[d["field"]]
    test = any(f[0] == "is_test_account" and f[2] is False for f in d["filters"])
    return f"active_{'non_test_' if test else ''}{grain}s"


def _describe(d: dict) -> str:
    grain = GRAIN[d["field"]]
    what = "Distinct accounts with at least one active service point" if grain == "account" else "Active service points"
    if any(f[0] == "is_test_account" for f in d["filters"]):
        what += ", excluding test accounts"
    return what


def extract(sources: Path = SOURCES) -> dict:
    metrics = {}
    for p in sorted(sources.iterdir()):
        parser = PARSERS.get(p.suffix)
        if not parser:
            continue
        d = parser(p)
        d["grain"] = GRAIN[d["field"]]
        d["description"] = _describe(d)
        d["status"] = "proposed"
        name = _name(d)
        if name in metrics:
            raise ExtractionError(f"two sources define {name}: {metrics[name]['source']} and {d['source']}")
        metrics[name] = d
    return metrics


def write(metrics: dict, path: Path = METRICS) -> Path:
    header = ("# GENERATED by `edai extract` from sources/. Do not edit by hand: change the source artifacts\n"
              "# and re-run. Every metric starts as status: proposed; approval lives in semantic/reviews.json.\n")
    path.write_text(header + yaml.safe_dump({"metrics": metrics}, sort_keys=False, width=110, default_flow_style=None))
    return path
