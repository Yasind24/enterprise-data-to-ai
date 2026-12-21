"""BigQuery target. STATUS: written, not executed. Nothing in this repo has run against BigQuery.

`python -m edai.bigquery --project P --dataset D` prints the bq commands that would create the table from the CSV
and one view per metric, using SQL compiled from the same semantic model as the local SQLite path. Review the
output before running any of it: it creates resources in your Google Cloud project.
"""
from __future__ import annotations

import argparse
import shlex

from . import ROOT
from .compiler import compile_metric
from .semantic import SemanticModel

SCHEMA = "service_point_id:STRING,account_id:STRING,domain:STRING,status:STRING,is_test_account:BOOL"


def commands(project: str, dataset: str, location: str = "asia-south1") -> list[str]:
    q = shlex.quote
    table = f"{project}.{dataset}.service_points"
    out = [f"bq --location={q(location)} mk --dataset {q(f'{project}:{dataset}')}",
           f"bq load --source_format=CSV --skip_leading_rows=1 {q(f'{project}:{dataset}.service_points')} "
           f"{q(str(ROOT / 'data' / 'service_points.csv'))} {SCHEMA}"]
    for m in SemanticModel().metrics():
        sql = compile_metric(m, dialect="bigquery", table=f"`{table}`").sql.replace("\n", " ")
        out.append(f"bq mk --use_legacy_sql=false --view {q(sql)} {q(f'{project}:{dataset}.metric_{m['name']}')}")
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--project", required=True)
    ap.add_argument("--dataset", default="edai_demo")
    ap.add_argument("--location", default="asia-south1")
    a = ap.parse_args()
    print("# NOT EXECUTED. Review, then run these yourself if you want the BigQuery version.")
    print("\n".join(commands(a.project, a.dataset, a.location)))


if __name__ == "__main__":
    main()
