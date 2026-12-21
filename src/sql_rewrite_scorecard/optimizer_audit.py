# Copyright 2026 Zuhal Karadavut
# SPDX-License-Identifier: Apache-2.0

"""Empirical audit of SQLite3, DuckDB, and sqlglot.optimizer against Lean 4 3VL rules."""

from __future__ import annotations

import argparse
import json
import pathlib
import platform
import sqlite3
from collections.abc import Sequence
from typing import Any

import duckdb
import sqlglot
from sqlglot import optimizer
from sqlglot.optimizer import simplify

from sql_rewrite_scorecard.optimizer_engine import (
    build_duckdb_db,
    build_sqlite_db,
    compare_engines,
    make_schemas,
    rows_meet,
    run_sql_duckdb,
    run_sql_sqlite,
    run_sqlglot_suite,
    sort_rows,
)
from sql_rewrite_scorecard.optimizer_rules import audit_ten_rules


def audit_boundary_cases() -> list[dict[str, Any]]:
    """Audit boundary cases where NOT NULL base schemas meet outer joins."""
    nullable_schema, not_null_schema = make_schemas()

    ddl_strict_nn_duckdb = [
        "CREATE TABLE l (id INT NOT NULL, k INT NOT NULL, x INT NOT NULL, flag BOOLEAN NOT NULL);",
        "INSERT INTO l VALUES (1, 10, 1, TRUE), (2, 20, 2, FALSE);",
        "CREATE TABLE r (k INT NOT NULL, val INT NOT NULL, y INT NOT NULL, flag BOOLEAN NOT NULL);",
        "INSERT INTO r VALUES (10, 99, 2, TRUE), (30, 50, 3, FALSE);",
    ]
    ddl_strict_nn_sqlite = [
        "CREATE TABLE l (id INT NOT NULL, k INT NOT NULL, x INT NOT NULL, flag INT NOT NULL);",
        "INSERT INTO l VALUES (1, 10, 1, 1), (2, 20, 2, 0);",
        "CREATE TABLE r (k INT NOT NULL, val INT NOT NULL, y INT NOT NULL, flag INT NOT NULL);",
        "INSERT INTO r VALUES (10, 99, 2, 1), (30, 50, 3, 0);",
    ]

    dk = build_duckdb_db(ddl_strict_nn_duckdb)
    sq = build_sqlite_db(ddl_strict_nn_sqlite)

    cases: list[dict[str, Any]] = [
        {
            "id": "B1_left_join_tautology_where",
            "title": "LEFT JOIN with NOT NULL right column and WHERE r.flag OR NOT r.flag",
            "related_rules": [4, 5],
            "optimizer_pass": "annotate_types + simplify.remove_complements",
            "schema_mode": "not_null",
            "query": "SELECT l.id, r.flag FROM l LEFT JOIN r ON l.k = r.k WHERE r.flag OR NOT r.flag",
            "constant_propagation": False,
        },
        {
            "id": "B2_right_join_tautology_where",
            "title": "RIGHT JOIN with NOT NULL left column and WHERE l.flag OR NOT l.flag",
            "related_rules": [4, 5],
            "optimizer_pass": "annotate_types + simplify.remove_complements",
            "schema_mode": "not_null",
            "query": "SELECT l.id, r.k FROM l RIGHT JOIN r ON l.k = r.k WHERE l.flag OR NOT l.flag",
            "constant_propagation": False,
        },
        {
            "id": "B3_full_join_tautology_where",
            "title": "FULL OUTER JOIN with NOT NULL right column and WHERE r.flag OR NOT r.flag",
            "related_rules": [4, 5],
            "optimizer_pass": "annotate_types + simplify.remove_complements",
            "schema_mode": "not_null",
            "query": "SELECT l.id, r.k FROM l FULL OUTER JOIN r ON l.k = r.k WHERE r.flag OR NOT r.flag",
            "constant_propagation": False,
        },
        {
            "id": "B4_cte_left_join_tautology_where",
            "title": "CTE over LEFT JOIN with NOT NULL column and WHERE j.flag OR NOT j.flag",
            "related_rules": [4, 5],
            "optimizer_pass": "merge_subqueries + annotate_types + simplify.remove_complements",
            "schema_mode": "not_null",
            "query": (
                "WITH j AS (SELECT l.id, r.flag FROM l LEFT JOIN r ON l.k = r.k) "
                "SELECT j.id FROM j WHERE j.flag OR NOT j.flag"
            ),
            "constant_propagation": False,
        },
        {
            "id": "B5_left_join_absorption_where",
            "title": "LEFT JOIN with NOT NULL column and absorption r.flag OR (NOT r.flag AND l.id = 2)",
            "related_rules": [4, 5],
            "optimizer_pass": "annotate_types + simplify.absorb_and_eliminate",
            "schema_mode": "not_null",
            "query": "SELECT l.id FROM l LEFT JOIN r ON l.k = r.k WHERE r.flag OR (NOT r.flag AND l.id = 2)",
            "constant_propagation": False,
        },
        {
            "id": "B6_left_join_contradiction_select",
            "title": "LEFT JOIN with NOT NULL INT column and SELECT (r.val = 99 AND r.val <> 99)",
            "related_rules": [4, 5],
            "optimizer_pass": "annotate_types + simplify._simplify_comparison",
            "schema_mode": "not_null",
            "query": "SELECT l.id, (r.val = 99 AND r.val <> 99) AS res FROM l LEFT JOIN r ON l.k = r.k",
            "constant_propagation": False,
        },
        {
            "id": "B7_left_join_contradiction_is_null",
            "title": "LEFT JOIN with NOT NULL INT column and WHERE (r.val = 99 AND r.val <> 99) IS NULL",
            "related_rules": [4, 5],
            "optimizer_pass": "annotate_types + simplify._simplify_comparison",
            "schema_mode": "not_null",
            "query": "SELECT l.id FROM l LEFT JOIN r ON l.k = r.k WHERE (r.val = 99 AND r.val <> 99) IS NULL",
            "constant_propagation": False,
        },
        {
            "id": "B8_left_join_constant_propagation",
            "title": "LEFT JOIN with NOT NULL INT column and simplify(constant_propagation=True)",
            "related_rules": [4, 5],
            "optimizer_pass": "annotate_types + simplify.propagate_constants",
            "schema_mode": "not_null",
            "query": "SELECT l.id, (r.val = 1 AND r.val + 1 = 0) AS res FROM l LEFT JOIN r ON l.k = r.k",
            "constant_propagation": True,
        },
        {
            "id": "C1_nullable_schema_same_left_join_tautology",
            "title": "Control: same LEFT JOIN query under nullable schema (sqlglot stays sound)",
            "related_rules": [4, 5],
            "optimizer_pass": "annotate_types + simplify.remove_complements",
            "schema_mode": "nullable",
            "query": "SELECT l.id, r.flag FROM l LEFT JOIN r ON l.k = r.k WHERE r.flag OR NOT r.flag",
            "constant_propagation": False,
        },
        {
            "id": "C2_direct_not_null_tautology_no_outer_join",
            "title": "Control: single-table NOT NULL column tautology (sound rewrite to drop WHERE)",
            "related_rules": [4],
            "optimizer_pass": "annotate_types + simplify.remove_complements",
            "schema_mode": "not_null",
            "query": "SELECT l.id FROM l WHERE l.flag OR NOT l.flag",
            "constant_propagation": False,
        },
    ]

    output: list[dict[str, Any]] = []
    for case in cases:
        schema = not_null_schema if case["schema_mode"] == "not_null" else nullable_schema
        q = case["query"]

        dk_orig = run_sql_duckdb(dk, q)
        sq_orig = run_sql_sqlite(sq, q)

        def optimize_for_dialect(
            dialect: str, query_text: str = q, cur_schema: Any = schema, cp: bool = bool(case["constant_propagation"])
        ) -> str:
            ast = optimizer.optimize(query_text, schema=cur_schema, dialect=dialect)
            if cp:
                ast = simplify.simplify(ast, constant_propagation=True, dialect=dialect)
            return ast.sql(dialect=dialect)

        opt_duckdb_sql = optimize_for_dialect("duckdb")
        opt_sqlite_sql = optimize_for_dialect("sqlite")
        opt_postgres_sql = optimize_for_dialect("postgres")

        dk_opt = run_sql_duckdb(dk, opt_duckdb_sql)
        sq_opt = run_sql_sqlite(sq, opt_sqlite_sql)

        output.append(
            {
                "id": case["id"],
                "title": case["title"],
                "related_rules": case["related_rules"],
                "optimizer_pass": case["optimizer_pass"],
                "schema_mode": case["schema_mode"],
                "original_sql": q,
                "optimized_sql_duckdb": opt_duckdb_sql,
                "optimized_sql_sqlite": opt_sqlite_sql,
                "optimized_sql_postgres": opt_postgres_sql,
                "duckdb_orig_rows": dk_orig,
                "duckdb_opt_rows": dk_opt,
                "duckdb_silent_flip": dk_orig != dk_opt,
                "sqlite_orig_rows": sq_orig,
                "sqlite_opt_rows": sq_opt,
                "sqlite_silent_flip": sq_orig != sq_opt,
            }
        )

    return output


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run empirical SQLite3, DuckDB, and sqlglot.optimizer audit.")
    parser.add_argument(
        "--out",
        default="results/optimizer_audit.json",
        help="Path to write structured JSON report.",
    )
    args = parser.parse_args(argv)

    ten_rules = audit_ten_rules()
    boundary_cases = audit_boundary_cases()

    lean_matches = sum(1 for r in ten_rules if r["engine_ground_truth"]["matches_lean_4"])
    direct_nullable_flips = sum(
        1
        for r in ten_rules
        if not r["sqlglot_audit"]["optimize_modes"]["nullable_schema_duckdb"]["duckdb_preserved"]
        or not r["sqlglot_audit"]["optimize_modes"]["nullable_schema_sqlite"]["sqlite_preserved"]
    )
    boundary_flips_dk = sum(1 for c in boundary_cases if c["duckdb_silent_flip"])
    boundary_flips_sq = sum(1 for c in boundary_cases if c["sqlite_silent_flip"])

    payload = {
        "environment": {
            "python": platform.python_version(),
            "sqlite3": sqlite3.sqlite_version,
            "duckdb": duckdb.__version__,
            "sqlglot": sqlglot.__version__,
            "lean_toolchain": pathlib.Path("lean-toolchain").read_text(encoding="utf-8").strip()
            if pathlib.Path("lean-toolchain").exists()
            else "unknown",
        },
        "summary": {
            "rules_audited": len(ten_rules),
            "engine_ground_truth_matches_lean_4": lean_matches,
            "sqlglot_direct_10_rules_nullable_flips": direct_nullable_flips,
            "sqlglot_boundary_cases_tested": len(boundary_cases),
            "sqlglot_boundary_silent_flips_duckdb": boundary_flips_dk,
            "sqlglot_boundary_silent_flips_sqlite": boundary_flips_sq,
            "root_cause_location": "sqlglot/optimizer/annotate_types.py:555",
            "root_cause_summary": (
                "annotate_types sets expr.meta['nonnull'] = True whenever a base table "
                "column has nullable=False in the provided schema, without clearing "
                "nonnull on the NULL-producing side of LEFT, RIGHT, or FULL OUTER JOINs. "
                "Downstream simplify passes (remove_complements, absorb_and_eliminate, "
                "_simplify_comparison, and propagate_constants) then execute classical "
                "two-valued logic rewrites that silently alter results on unmatched "
                "outer-join rows."
            ),
        },
        "ten_rules": ten_rules,
        "boundary_cases": boundary_cases,
    }

    out_path = pathlib.Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8", newline="\n")

    print(f"Audit complete: Lean 4 vs SQLite3/DuckDB ground truth {lean_matches}/{len(ten_rules)} match.")
    print(
        f"sqlglot {sqlglot.__version__}: {direct_nullable_flips}/{len(ten_rules)} flips on "
        f"direct 10 rules (nullable schema); {boundary_flips_dk}/{len(boundary_cases)} DuckDB "
        f"and {boundary_flips_sq}/{len(boundary_cases)} SQLite3 silent flips on outer-join "
        f"NOT NULL boundary cases."
    )
    print(f"Wrote {out_path}")
    return 0


__all__ = [
    "audit_boundary_cases",
    "audit_ten_rules",
    "build_duckdb_db",
    "build_sqlite_db",
    "compare_engines",
    "main",
    "make_schemas",
    "rows_meet",
    "run_sql_duckdb",
    "run_sql_sqlite",
    "run_sqlglot_suite",
    "sort_rows",
]
