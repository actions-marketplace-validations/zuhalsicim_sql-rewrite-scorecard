# Copyright 2026 Zuhal Karadavut
# SPDX-License-Identifier: Apache-2.0

"""SQLite3, DuckDB, and sqlglot execution helpers for the 10-rule 3VL optimizer audit."""

from __future__ import annotations

import sqlite3
from typing import Any

import duckdb
import sqlglot
from sqlglot import exp, optimizer
from sqlglot.optimizer import (
    eliminate_subqueries,
    pushdown_predicates,
    qualify,
    simplify,
    unnest_subqueries,
)


def sort_rows(rows: list[tuple[Any, ...]]) -> list[list[Any]]:
    """Deterministically sort query result rows with NULLs ordered last."""

    def row_key(row: tuple[Any, ...]) -> tuple[tuple[int, str], ...]:
        return tuple((1, "") if v is None else (0, str(v)) for v in row)

    return [list(r) for r in sorted(rows, key=row_key)]


def rows_meet(expected: str, rows: dict[str, Any]) -> bool:
    """True when both engines' rows stand in `expected` ('matched' or 'diverged') to each other."""
    if expected not in {"matched", "diverged"}:
        raise ValueError(f"expected relationship must be 'matched' or 'diverged', not {expected!r}")
    sqlite_same = rows["sqlite_orig"] == rows["sqlite_naive"]
    duck_same = rows["duckdb_orig"] == rows["duckdb_naive"]
    want_same = expected == "matched"
    return sqlite_same is want_same and duck_same is want_same


def build_sqlite_db(ddl_statements: list[str]) -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    for stmt in ddl_statements:
        conn.execute(stmt)
    return conn


def build_duckdb_db(ddl_statements: list[str]) -> duckdb.DuckDBPyConnection:
    conn = duckdb.connect(":memory:")
    for stmt in ddl_statements:
        conn.execute(stmt)
    return conn


def run_sql_sqlite(conn: sqlite3.Connection, sql: str) -> list[list[Any]]:
    return sort_rows(conn.execute(sql).fetchall())


def run_sql_duckdb(conn: duckdb.DuckDBPyConnection, sql: str) -> list[list[Any]]:
    return sort_rows(conn.execute(sql).fetchall())


def compare_engines(
    ddl: list[str],
    original_sql: str,
    naive_sql: str,
    *,
    expected: str,
) -> tuple[dict[str, Any], sqlite3.Connection, duckdb.DuckDBPyConnection]:
    """Run one counterexample's SQL and DDL on SQLite and DuckDB."""
    sqlite_conn = build_sqlite_db(ddl)
    duck_conn = build_duckdb_db(ddl)
    record: dict[str, Any] = {
        "sqlite_orig": run_sql_sqlite(sqlite_conn, original_sql),
        "sqlite_naive": run_sql_sqlite(sqlite_conn, naive_sql),
        "duckdb_orig": run_sql_duckdb(duck_conn, original_sql),
        "duckdb_naive": run_sql_duckdb(duck_conn, naive_sql),
    }
    record["meets_expected"] = rows_meet(expected, record)
    return record, sqlite_conn, duck_conn


def make_schemas() -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    nn_int = exp.DataType.build("INT", nullable=False)
    nn_bool = exp.DataType.build("BOOLEAN", nullable=False)

    nullable_schema: dict[str, dict[str, Any]] = {
        "l": {"id": "INT", "k": "INT", "x": "INT", "flag": "BOOLEAN"},
        "r": {"k": "INT", "val": "INT", "y": "INT", "flag": "BOOLEAN"},
        "t": {"id": "INT", "x": "INT", "y": "INT", "a": "INT", "b": "INT", "col": "INT"},
    }
    not_null_schema: dict[str, dict[str, Any]] = {
        "l": {"id": nn_int, "k": nn_int, "x": nn_int, "flag": nn_bool},
        "r": {"k": nn_int, "val": nn_int, "y": nn_int, "flag": nn_bool},
        "t": {
            "id": nn_int,
            "x": nn_int,
            "y": nn_int,
            "a": nn_int,
            "b": nn_int,
            "col": nn_int,
        },
    }
    return nullable_schema, not_null_schema


def run_sqlglot_suite(
    query: str,
    nullable_schema: dict[str, dict[str, Any]],
    not_null_schema: dict[str, dict[str, Any]],
    sq_conn: sqlite3.Connection,
    dk_conn: duckdb.DuckDBPyConnection,
) -> dict[str, Any]:
    """Run sqlglot optimizer modes and passes, then execute on SQLite3 and DuckDB."""
    orig_sq = run_sql_sqlite(sq_conn, query)
    orig_dk = run_sql_duckdb(dk_conn, query)

    modes: dict[str, Any] = {}
    configs: list[tuple[str, dict[str, dict[str, Any]] | None, str, dict[str, Any]]] = [
        ("schema_free_duckdb", None, "duckdb", {"validate_qualify_columns": False}),
        ("nullable_schema_duckdb", nullable_schema, "duckdb", {}),
        ("nullable_schema_postgres", nullable_schema, "postgres", {}),
        ("nullable_schema_sqlite", nullable_schema, "sqlite", {}),
        ("not_null_schema_duckdb", not_null_schema, "duckdb", {}),
        ("not_null_schema_postgres", not_null_schema, "postgres", {}),
        ("not_null_schema_sqlite", not_null_schema, "sqlite", {}),
    ]

    for label, schema, dialect, extra_kwargs in configs:
        opt_ast = optimizer.optimize(query, schema=schema, dialect=dialect, **extra_kwargs)
        opt_sql = opt_ast.sql(dialect=dialect)
        entry: dict[str, Any] = {"dialect": dialect, "optimized_sql": opt_sql}

        if dialect == "duckdb":
            dk_res = run_sql_duckdb(dk_conn, opt_sql)
            entry["duckdb_rows"] = dk_res
            entry["duckdb_preserved"] = dk_res == orig_dk
        elif dialect == "sqlite":
            sq_res = run_sql_sqlite(sq_conn, opt_sql)
            entry["sqlite_rows"] = sq_res
            entry["sqlite_preserved"] = sq_res == orig_sq
        else:
            dk_res = run_sql_duckdb(dk_conn, opt_sql)
            entry["duckdb_exec_of_postgres_sql_rows"] = dk_res
            entry["duckdb_preserved"] = dk_res == orig_dk

        if label.startswith("not_null_schema"):
            entry["note"] = (
                "NOT NULL schema passed against nullable test table only to inspect "
                "whether sqlglot transforms the AST under nonnull metadata."
            )
        modes[label] = entry

    passes: dict[str, Any] = {}
    parsed = sqlglot.parse_one(query, dialect="duckdb")
    qualified = qualify.qualify(parsed.copy(), schema=nullable_schema, dialect="duckdb")

    pass_runs = [
        ("qualify", qualified.copy()),
        ("unnest_subqueries", unnest_subqueries.unnest_subqueries(qualified.copy())),
        ("pushdown_predicates", pushdown_predicates.pushdown_predicates(qualified.copy(), dialect="duckdb")),
        ("eliminate_subqueries", eliminate_subqueries.eliminate_subqueries(qualified.copy())),
        ("simplify_default", simplify.simplify(qualified.copy(), dialect="duckdb")),
        (
            "simplify_coalesce_and_constprop",
            simplify.simplify(
                qualified.copy(),
                constant_propagation=True,
                coalesce_simplification=True,
                dialect="duckdb",
            ),
        ),
    ]

    for pname, past in pass_runs:
        psql = past.sql(dialect="duckdb")
        dk_res = run_sql_duckdb(dk_conn, psql)
        passes[pname] = {
            "sql": psql,
            "duckdb_rows": dk_res,
            "duckdb_preserved": dk_res == orig_dk,
        }

    return {
        "orig_sqlite_rows": orig_sq,
        "orig_duckdb_rows": orig_dk,
        "optimize_modes": modes,
        "individual_passes": passes,
    }


def build_rule_record(
    *,
    rule: int,
    name: str,
    lean_verdict: str,
    lean_theorems: list[str],
    original_sql: str,
    naive_rewrite_sql: str,
    engine_ground_truth: dict[str, Any],
    sqlglot_audit: dict[str, Any],
    sqlglot_summary: str,
) -> dict[str, Any]:
    return {
        "rule": rule,
        "name": name,
        "lean_verdict": lean_verdict,
        "lean_theorems": lean_theorems,
        "original_sql": original_sql,
        "naive_rewrite_sql": naive_rewrite_sql,
        "engine_ground_truth": engine_ground_truth,
        "sqlglot_audit": sqlglot_audit,
        "sqlglot_summary": sqlglot_summary,
    }
