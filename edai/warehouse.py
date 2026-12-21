"""Local warehouses over the seed CSV.

    sqlite  in-memory SQLite, stdlib only, so the demo runs anywhere (default)
    duckdb  in-process DuckDB reading the CSV with typed columns (pip install -e ".[duckdb]")

Both take SQL compiled from the same semantic model, in their own dialect. Tests check they agree.
"""
from __future__ import annotations

import csv
import sqlite3
from pathlib import Path

from . import ROOT

CSV = ROOT / "data" / "service_points.csv"
BOOL_FIELDS = {"is_test_account"}


class Warehouse:
    dialect = "sqlite"
    label = "SQLite (in memory)"

    def __init__(self, csv_path: Path = CSV, table: str = "service_points"):
        self.table = table
        self.con = sqlite3.connect(":memory:", check_same_thread=False)
        self.con.row_factory = sqlite3.Row
        with open(csv_path, newline="") as fh:
            rows = list(csv.DictReader(fh))
        if not rows:
            raise ValueError(f"{csv_path} is empty")
        cols = list(rows[0])
        defs = ", ".join(f"{c} {'INTEGER' if c in BOOL_FIELDS else 'TEXT'}" for c in cols)
        self.con.execute(f"CREATE TABLE {table} ({defs})")
        for r in rows:
            vals = [(1 if r[c].strip().lower() == "true" else 0) if c in BOOL_FIELDS else r[c].strip() for c in cols]
            self.con.execute(f"INSERT INTO {table} VALUES ({', '.join('?' * len(cols))})", vals)
        self.columns = cols

    def scalar(self, sql: str):
        return self.con.execute(sql).fetchone()[0]

    def rows(self, sql: str) -> list[dict]:
        return [dict(r) for r in self.con.execute(sql).fetchall()]

    def all_rows(self) -> list[dict]:
        out = self.rows(f"SELECT * FROM {self.table} ORDER BY service_point_id")
        for r in out:
            for c in BOOL_FIELDS:
                r[c] = bool(r[c])
        return out


class DuckDBWarehouse:
    dialect = "duckdb"
    label = "DuckDB (in process)"

    def __init__(self, csv_path: Path = CSV, table: str = "service_points"):
        try:
            import duckdb
        except ImportError as e:
            raise RuntimeError('DuckDB is not installed: pip install -e ".[duckdb]"') from e
        self.table = table
        self.con = duckdb.connect(":memory:")
        types = {"service_point_id": "VARCHAR", "account_id": "VARCHAR", "domain": "VARCHAR", "status": "VARCHAR",
                 "is_test_account": "BOOLEAN"}
        self.con.execute(f"CREATE TABLE {table} AS SELECT * FROM read_csv(?, header = true, columns = {types!r})",
                         [str(csv_path)])
        self.columns = [r[0] for r in self.con.execute(f"DESCRIBE {table}").fetchall()]

    def scalar(self, sql: str):
        return self.con.execute(sql).fetchone()[0]

    def rows(self, sql: str) -> list[dict]:
        cur = self.con.execute(sql)
        names = [d[0] for d in cur.description]
        return [dict(zip(names, r)) for r in cur.fetchall()]

    def all_rows(self) -> list[dict]:
        return self.rows(f"SELECT * FROM {self.table} ORDER BY service_point_id")


ENGINES = {"sqlite": Warehouse, "duckdb": DuckDBWarehouse}


def open_warehouse(engine: str = "sqlite"):
    if engine not in ENGINES:
        raise ValueError(f"engine must be one of {', '.join(ENGINES)}")
    return ENGINES[engine]()
