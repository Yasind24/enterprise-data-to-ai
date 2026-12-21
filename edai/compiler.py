"""Compile a semantic metric (plus optional dimension filters) into SQL, and describe its lineage.

The SQL is the only path to a number: no interpreter, rule-based or model-based, ever computes a count.
Dialects: SQLite and DuckDB (both run locally on the CSV) and BigQuery (see edai/bigquery.py; not run).
"""
from __future__ import annotations

from dataclasses import dataclass

DIALECTS = ("sqlite", "duckdb", "bigquery")


def _value(v, dialect: str) -> str:
    if isinstance(v, bool):
        if dialect == "sqlite":  # the CSV loader stores booleans as 0/1
            return "1" if v else "0"
        return "TRUE" if v else "FALSE"
    return "'" + str(v).replace("'", "''") + "'"


def _cond(f, dialect: str) -> str:
    field, op, value = f
    return f"{field} {op} {_value(value, dialect)}"


@dataclass
class Compiled:
    sql: str
    evidence_sql: str
    filters: list
    fields: list[str]


def compile_metric(metric: dict, where: dict | None = None, dialect: str = "sqlite",
                   table: str = "service_points") -> Compiled:
    if dialect not in DIALECTS:
        raise ValueError(f"dialect must be one of {DIALECTS}")
    if metric["measure"] != "count_distinct":
        raise ValueError(f"unsupported measure {metric['measure']}")
    filters = [list(f) for f in metric["filters"]] + [[k, "=", v] for k, v in (where or {}).items()]
    conds = " AND ".join(_cond(f, dialect) for f in filters) or "TRUE"
    field = metric["field"]
    sql = f"SELECT COUNT(DISTINCT {field}) AS value\nFROM {table}\nWHERE {conds}"
    agg = {"sqlite": "GROUP_CONCAT(service_point_id)",
           "duckdb": "STRING_AGG(service_point_id, ',' ORDER BY service_point_id)",
           "bigquery": "STRING_AGG(service_point_id, ',' ORDER BY service_point_id)"}[dialect]
    evidence = (f"SELECT {field}, {agg} AS service_points\nFROM {table}\nWHERE {conds}\n"
                f"GROUP BY {field}\nORDER BY {field}")
    fields = sorted({field, *(f[0] for f in filters)})
    return Compiled(sql=sql, evidence_sql=evidence, filters=filters, fields=fields)


ENGINE_LABEL = {"sqlite": "SQLite", "duckdb": "DuckDB"}


def lineage(metric: dict, where: dict | None = None, model: dict | None = None, dialect: str = "sqlite") -> list[dict]:
    """Steps from the source artifact to the executed query, in order. `model` is the dataset block."""
    c = compile_metric(metric, where, dialect)
    fields = (model or {}).get("fields", {})
    steps = [
        {"step": "source", "label": f"{metric['source_type']}: {metric['source_object']}",
         "detail": metric["expression"], "ref": metric["source"], "simulated": True},
        {"step": "extracted", "label": f"Proposed metric `{metric['name']}`",
         "detail": f"count distinct {metric['field']} where "
                   + " and ".join(f"{a} {o} {b!r}" for a, o, b in metric["filters"]),
         "ref": "semantic/metrics.yaml"},
        {"step": "review", "label": "Approved for: " + ", ".join(metric["approved_for"]) if metric.get("approved_for")
         else "Not approved (proposal)", "detail": metric.get("status", "proposed"), "ref": "semantic/reviews.json"},
    ]
    if where:
        steps.append({"step": "question filter", "label": "Filter from the question",
                      "detail": ", ".join(f"{k} = {v!r}" for k, v in where.items())})
    steps.append({"step": "fields", "label": "Source fields",
                  "detail": "; ".join(f"{f}: {fields.get(f, {}).get('description', '')}".rstrip(": ")
                                      for f in c.fields), "ref": "data/service_points.csv"})
    steps.append({"step": "query", "label": f"Executed SQL ({ENGINE_LABEL[dialect]} over the CSV)", "detail": c.sql})
    return steps
