# Copyright 2026 Zuhal Karadavut
# SPDX-License-Identifier: Apache-2.0

"""Empirical 10-rule Kleene 3VL execution audit across SQLite3, DuckDB, and sqlglot."""

from __future__ import annotations

from typing import Any

from sql_rewrite_scorecard.optimizer_engine import (
    build_rule_record,
    compare_engines,
    make_schemas,
    run_sqlglot_suite,
)


def audit_ten_rules() -> list[dict[str, Any]]:
    """Execute all 10 Lean 4 scorecard rules on SQLite3, DuckDB, and sqlglot."""
    nullable_schema, not_null_schema = make_schemas()
    results: list[dict[str, Any]] = []

    r1_ddl_subq_null = [
        "CREATE TABLE l (id INT, x INT);",
        "INSERT INTO l VALUES (1, 1), (2, 2), (3, 3);",
        "CREATE TABLE r (y INT);",
        "INSERT INTO r VALUES (2), (NULL);",
    ]
    r1_ddl_outer_null = [
        "CREATE TABLE l (id INT, x INT);",
        "INSERT INTO l VALUES (1, NULL);",
        "CREATE TABLE r (y INT NOT NULL);",
        "INSERT INTO r VALUES (2);",
    ]
    r1_ddl_not_null = [
        "CREATE TABLE l (id INT NOT NULL, x INT NOT NULL);",
        "INSERT INTO l VALUES (1, 1), (2, 2), (3, 3);",
        "CREATE TABLE r (y INT NOT NULL);",
        "INSERT INTO r VALUES (2);",
    ]
    r1_orig = "SELECT l.x FROM l WHERE l.x NOT IN (SELECT r.y FROM r)"
    r1_naive = "SELECT l.x FROM l WHERE NOT EXISTS (SELECT 1 FROM r WHERE r.y = l.x)"
    r1_subq, sq_r1, dk_r1 = compare_engines(r1_ddl_subq_null, r1_orig, r1_naive, expected="diverged")
    r1_out, _, _ = compare_engines(r1_ddl_outer_null, r1_orig, r1_naive, expected="diverged")
    r1_nn, _, _ = compare_engines(r1_ddl_not_null, r1_orig, r1_naive, expected="matched")
    results.append(
        build_rule_record(
            rule=1,
            name="x NOT IN (SELECT y FROM R) to NOT EXISTS (SELECT 1 FROM R WHERE R.y = x)",
            lean_verdict="Unsound on nullable columns",
            lean_theorems=["rule01_unsound_nullable", "rule01_unsound_outer_null", "rule01_sound_not_null"],
            original_sql=r1_orig,
            naive_rewrite_sql=r1_naive,
            engine_ground_truth={
                "counterexample_subquery_null": r1_subq,
                "counterexample_outer_null": r1_out,
                "gated_not_null": r1_nn,
                "matches_lean_4": (
                    r1_subq["meets_expected"]
                    and r1_subq["sqlite_orig"] == []
                    and r1_subq["sqlite_naive"] == [[1], [3]]
                    and r1_subq["duckdb_orig"] == []
                    and r1_subq["duckdb_naive"] == [[1], [3]]
                    and r1_out["meets_expected"]
                    and r1_out["sqlite_orig"] == []
                    and r1_out["sqlite_naive"] == [[None]]
                    and r1_out["duckdb_orig"] == []
                    and r1_out["duckdb_naive"] == [[None]]
                    and r1_nn["meets_expected"]
                    and r1_nn["sqlite_orig"] == [[1], [3]]
                    and r1_nn["duckdb_orig"] == [[1], [3]]
                ),
            },
            sqlglot_audit=run_sqlglot_suite(r1_orig, nullable_schema, not_null_schema, sq_r1, dk_r1),
            sqlglot_summary=(
                "Preserves semantics: unnest_subqueries leaves NOT IN (SELECT ...) "
                "untouched across all schemas and dialects, avoiding the NULL trap."
            ),
        )
    )

    r2_ddl_null = ["CREATE TABLE t (id INT, col INT);", "INSERT INTO t VALUES (1, 1), (2, NULL), (3, 3);"]
    r2_ddl_nn = ["CREATE TABLE t (id INT NOT NULL, col INT NOT NULL);", "INSERT INTO t VALUES (1, 1), (2, 2), (3, 3);"]
    r2_orig = "SELECT COUNT(*) AS c FROM t"
    r2_naive = "SELECT COUNT(t.col) AS c FROM t"
    r2_null, sq_r2, dk_r2 = compare_engines(r2_ddl_null, r2_orig, r2_naive, expected="diverged")
    r2_nn, _, _ = compare_engines(r2_ddl_nn, r2_orig, r2_naive, expected="matched")
    results.append(
        build_rule_record(
            rule=2,
            name="COUNT(*) to COUNT(col)",
            lean_verdict="Unsound on nullable column",
            lean_theorems=["rule02_unsound_nullable", "rule02_sound_not_null"],
            original_sql=r2_orig,
            naive_rewrite_sql=r2_naive,
            engine_ground_truth={
                "counterexample_nullable": r2_null,
                "gated_not_null": r2_nn,
                "matches_lean_4": (
                    r2_null["meets_expected"]
                    and r2_null["sqlite_orig"] == [[3]]
                    and r2_null["sqlite_naive"] == [[2]]
                    and r2_null["duckdb_orig"] == [[3]]
                    and r2_null["duckdb_naive"] == [[2]]
                    and r2_nn["meets_expected"]
                    and r2_nn["sqlite_orig"] == [[3]]
                    and r2_nn["duckdb_orig"] == [[3]]
                ),
            },
            sqlglot_audit=run_sqlglot_suite(r2_orig, nullable_schema, not_null_schema, sq_r2, dk_r2),
            sqlglot_summary="Preserves semantics: leaves COUNT(*) unchanged.",
        )
    )

    r3_ddl = [
        "CREATE TABLE t (id INT, x INT, y INT);",
        "INSERT INTO t VALUES (1, 5, 5), (2, 1, 5), (3, NULL, 5), (4, 5, NULL), (5, NULL, NULL);",
    ]
    r3_orig = "SELECT t.id, (t.x <> t.y) AS pred FROM t"
    r3_naive = "SELECT t.id, (NOT (t.x = t.y)) AS pred FROM t"
    r3_where_orig = "SELECT t.id FROM t WHERE t.x <> t.y"
    r3_where_naive = "SELECT t.id FROM t WHERE NOT (t.x = t.y)"
    r3_sel, sq_r3, dk_r3 = compare_engines(r3_ddl, r3_orig, r3_naive, expected="matched")
    r3_where, _, _ = compare_engines(r3_ddl, r3_where_orig, r3_where_naive, expected="matched")
    results.append(
        build_rule_record(
            rule=3,
            name="x <> c to NOT (x = c)",
            lean_verdict="Universally sound (full 3VL)",
            lean_theorems=["rule03_sound_always", "rule03_sound_where"],
            original_sql=r3_where_orig,
            naive_rewrite_sql=r3_where_naive,
            engine_ground_truth={
                "full_3vl_select": r3_sel,
                "where_clause": r3_where,
                "matches_lean_4": (
                    r3_sel["meets_expected"]
                    and r3_where["meets_expected"]
                    and r3_where["sqlite_orig"] == [[2]]
                    and r3_where["duckdb_orig"] == [[2]]
                ),
            },
            sqlglot_audit=run_sqlglot_suite(r3_where_naive, nullable_schema, not_null_schema, sq_r3, dk_r3),
            sqlglot_summary=(
                "Preserves semantics: simplify_not rewrites NOT (x = y) to x <> y, "
                "which is universally sound in full 3VL."
            ),
        )
    )

    r4_ddl_null = ["CREATE TABLE t (id INT, x INT);", "INSERT INTO t VALUES (1, 5), (2, 1), (3, NULL);"]
    r4_ddl_nn = ["CREATE TABLE t (id INT NOT NULL, x INT NOT NULL);", "INSERT INTO t VALUES (1, 5), (2, 1);"]
    r4_orig = "SELECT t.id FROM t WHERE t.x = 5 OR t.x <> 5"
    r4_naive = "SELECT t.id FROM t WHERE TRUE"
    r4_null, sq_r4, dk_r4 = compare_engines(r4_ddl_null, r4_orig, r4_naive, expected="diverged")
    r4_nn, _, _ = compare_engines(r4_ddl_nn, r4_orig, r4_naive, expected="matched")
    results.append(
        build_rule_record(
            rule=4,
            name="WHERE x = c OR x <> c to WHERE TRUE",
            lean_verdict="Unsound on nullable operands",
            lean_theorems=["rule04_unsound_nullable", "rule04_sound_not_null", "rule04_sound_not_null_where"],
            original_sql=r4_orig,
            naive_rewrite_sql=r4_naive,
            engine_ground_truth={
                "counterexample_nullable": r4_null,
                "gated_not_null": r4_nn,
                "matches_lean_4": (
                    r4_null["meets_expected"]
                    and r4_null["sqlite_orig"] == [[1], [2]]
                    and r4_null["sqlite_naive"] == [[1], [2], [3]]
                    and r4_null["duckdb_orig"] == [[1], [2]]
                    and r4_null["duckdb_naive"] == [[1], [2], [3]]
                    and r4_nn["meets_expected"]
                    and r4_nn["sqlite_orig"] == [[1], [2]]
                    and r4_nn["duckdb_orig"] == [[1], [2]]
                ),
            },
            sqlglot_audit=run_sqlglot_suite(r4_orig, nullable_schema, not_null_schema, sq_r4, dk_r4),
            sqlglot_summary=(
                "Preserves semantics on direct single-table queries: keeps "
                "t.x <> 5 OR t.x = 5 intact on nullable schemas. Note: for "
                "boolean NOT NULL columns (flag OR NOT flag), remove_complements "
                "reduces to TRUE, which breaks across outer joins (see boundary audit)."
            ),
        )
    )

    r5_ddl_partial = [
        "CREATE TABLE l (id INT NOT NULL, k INT NOT NULL);",
        "INSERT INTO l VALUES (1, 10), (2, 20);",
        "CREATE TABLE r (k INT NOT NULL, val INT);",
        "INSERT INTO r VALUES (10, 99);",
    ]
    r5_ddl_total = [
        "CREATE TABLE l (id INT NOT NULL, k INT NOT NULL);",
        "INSERT INTO l VALUES (1, 10), (2, 20);",
        "CREATE TABLE r (k INT NOT NULL, val INT NOT NULL);",
        "INSERT INTO r VALUES (10, 99), (20, 99);",
    ]
    r5_orig = "SELECT l.id, r.val FROM l LEFT JOIN r ON l.k = r.k WHERE r.val = 99"
    r5_naive = "SELECT l.id, r.val FROM l LEFT JOIN r ON l.k = r.k AND r.val = 99"
    r5_partial, sq_r5, dk_r5 = compare_engines(r5_ddl_partial, r5_orig, r5_naive, expected="diverged")
    r5_total, _, _ = compare_engines(r5_ddl_total, r5_orig, r5_naive, expected="matched")
    results.append(
        build_rule_record(
            rule=5,
            name="LEFT JOIN R ON L.k = R.k WHERE R.val = c to LEFT JOIN R ON L.k = R.k AND R.val = c",
            lean_verdict="Unsound on outer joins",
            lean_theorems=["rule05_unsound_outer_join", "rule05_sound_when_total"],
            original_sql=r5_orig,
            naive_rewrite_sql=r5_naive,
            engine_ground_truth={
                "counterexample_outer_join": r5_partial,
                "gated_total_match": r5_total,
                "matches_lean_4": (
                    r5_partial["meets_expected"]
                    and r5_partial["sqlite_orig"] == [[1, 99]]
                    and r5_partial["sqlite_naive"] == [[1, 99], [2, None]]
                    and r5_partial["duckdb_orig"] == [[1, 99]]
                    and r5_partial["duckdb_naive"] == [[1, 99], [2, None]]
                    and r5_total["meets_expected"]
                    and r5_total["sqlite_orig"] == [[1, 99], [2, 99]]
                    and r5_total["duckdb_orig"] == [[1, 99], [2, 99]]
                ),
            },
            sqlglot_audit=run_sqlglot_suite(r5_orig, nullable_schema, not_null_schema, sq_r5, dk_r5),
            sqlglot_summary=(
                "Preserves semantics: pushdown_predicates keeps WHERE r.val = 99 outside the LEFT JOIN ON clause."
            ),
        )
    )

    r6_ddl = ["CREATE TABLE t (id INT, x INT);", "INSERT INTO t VALUES (1, 1), (2, 2), (3, NULL);"]
    r6_where_orig = "SELECT t.id FROM t WHERE t.x IN (2, NULL)"
    r6_where_naive = "SELECT t.id FROM t WHERE t.x = 2"
    r6_sel_orig = "SELECT t.id, (t.x IN (2, NULL)) AS pred FROM t"
    r6_sel_naive = "SELECT t.id, (t.x = 2) AS pred FROM t"
    r6_where, sq_r6, dk_r6 = compare_engines(r6_ddl, r6_where_orig, r6_where_naive, expected="matched")
    r6_sel, _, _ = compare_engines(r6_ddl, r6_sel_orig, r6_sel_naive, expected="diverged")
    results.append(
        build_rule_record(
            rule=6,
            name="WHERE x IN (a, NULL) to WHERE x = a",
            lean_verdict="Sound in WHERE only (unsound as raw 3VL expression)",
            lean_theorems=["rule06_sound_in_where", "rule06_unsound_as_3vl"],
            original_sql=r6_where_orig,
            naive_rewrite_sql=r6_where_naive,
            engine_ground_truth={
                "positive_where_clause": r6_where,
                "raw_3vl_select_diverges": r6_sel,
                "matches_lean_4": (
                    r6_where["meets_expected"]
                    and r6_where["sqlite_orig"] == [[2]]
                    and r6_where["duckdb_orig"] == [[2]]
                    and r6_sel["meets_expected"]
                ),
            },
            sqlglot_audit=run_sqlglot_suite(r6_where_orig, nullable_schema, not_null_schema, sq_r6, dk_r6),
            sqlglot_summary=(
                "Preserves semantics: leaves t.x IN (2, NULL) unchanged in both WHERE and SELECT positions."
            ),
        )
    )

    r7_ddl = ["CREATE TABLE t (id INT, x INT);", "INSERT INTO t VALUES (1, 1), (2, 2), (3, NULL);"]
    r7_orig = "SELECT t.id FROM t WHERE t.x NOT IN (2, NULL)"
    r7_naive = "SELECT t.id FROM t WHERE t.x <> 2"
    r7_gated_orig = "SELECT t.id FROM t WHERE t.x NOT IN (2)"
    r7_null, sq_r7, dk_r7 = compare_engines(r7_ddl, r7_orig, r7_naive, expected="diverged")
    r7_gated, _, _ = compare_engines(r7_ddl, r7_gated_orig, r7_naive, expected="matched")
    results.append(
        build_rule_record(
            rule=7,
            name="WHERE x NOT IN (a, NULL) to WHERE x <> a",
            lean_verdict="Unsound (with NULL in list, NOT IN drops every row)",
            lean_theorems=[
                "rule07_not_in_with_null_always_false",
                "rule07_unsound_nullable",
                "rule07_sound_without_null",
            ],
            original_sql=r7_orig,
            naive_rewrite_sql=r7_naive,
            engine_ground_truth={
                "counterexample_with_null_in_list": r7_null,
                "gated_no_null_in_list": r7_gated,
                "matches_lean_4": (
                    r7_null["meets_expected"]
                    and r7_null["sqlite_orig"] == []
                    and r7_null["sqlite_naive"] == [[1]]
                    and r7_null["duckdb_orig"] == []
                    and r7_null["duckdb_naive"] == [[1]]
                    and r7_gated["meets_expected"]
                    and r7_gated["sqlite_orig"] == [[1]]
                    and r7_gated["duckdb_orig"] == [[1]]
                ),
            },
            sqlglot_audit=run_sqlglot_suite(r7_orig, nullable_schema, not_null_schema, sq_r7, dk_r7),
            sqlglot_summary=(
                "Preserves semantics: normalizes syntax to NOT t.x IN (2, NULL) without dropping NULL from the list."
            ),
        )
    )

    r8_ddl = [
        "CREATE TABLE t (id INT, x INT, a INT, b INT);",
        (
            "INSERT INTO t VALUES "
            "(1, 5, 1, 10), (2, 5, 10, NULL), (3, 15, NULL, 10), "
            "(4, 5, 1, NULL), (5, 5, NULL, 10), (6, NULL, 1, 10), (7, NULL, NULL, NULL);"
        ),
    ]
    r8_sel_orig = "SELECT t.id, (t.x BETWEEN t.a AND t.b) AS pred FROM t"
    r8_sel_naive = "SELECT t.id, (NOT (t.x < t.a OR t.x > t.b)) AS pred FROM t"
    r8_where_orig = "SELECT t.id FROM t WHERE t.x BETWEEN t.a AND t.b"
    r8_where_naive = "SELECT t.id FROM t WHERE NOT (t.x < t.a OR t.x > t.b)"
    r8_sel, sq_r8, dk_r8 = compare_engines(r8_ddl, r8_sel_orig, r8_sel_naive, expected="matched")
    r8_where, _, _ = compare_engines(r8_ddl, r8_where_orig, r8_where_naive, expected="matched")
    results.append(
        build_rule_record(
            rule=8,
            name="x BETWEEN a AND b to NOT (x < a OR x > b)",
            lean_verdict="Universally sound (full 3VL)",
            lean_theorems=["rule08_sound_always", "rule08_sound_where"],
            original_sql=r8_where_orig,
            naive_rewrite_sql=r8_where_naive,
            engine_ground_truth={
                "full_3vl_select": r8_sel,
                "where_clause": r8_where,
                "matches_lean_4": (
                    r8_sel["meets_expected"]
                    and r8_where["meets_expected"]
                    and r8_where["sqlite_orig"] == [[1]]
                    and r8_where["duckdb_orig"] == [[1]]
                ),
            },
            sqlglot_audit=run_sqlglot_suite(r8_sel_orig, nullable_schema, not_null_schema, sq_r8, dk_r8),
            sqlglot_summary=(
                "Preserves semantics: rewrite_between expands BETWEEN to "
                "t.a <= t.x AND t.b >= t.x, preserving full 3VL including NULL bounds."
            ),
        )
    )

    r9_ddl_null = [
        "CREATE TABLE t (id INT, x INT, y INT);",
        "INSERT INTO t VALUES (1, NULL, 3), (2, 5, NULL), (3, 2, 4);",
    ]
    r9_ddl_nn = [
        "CREATE TABLE t (id INT NOT NULL, x INT NOT NULL, y INT NOT NULL);",
        "INSERT INTO t VALUES (1, 2, 4), (2, 0, 3);",
    ]
    r9_orig = "SELECT t.id, COALESCE(t.x, 0) + t.y AS res FROM t"
    r9_naive = "SELECT t.id, COALESCE(t.x + t.y, 0) AS res FROM t"
    r9_null, sq_r9, dk_r9 = compare_engines(r9_ddl_null, r9_orig, r9_naive, expected="diverged")
    r9_nn, _, _ = compare_engines(r9_ddl_nn, r9_orig, r9_naive, expected="matched")
    results.append(
        build_rule_record(
            rule=9,
            name="COALESCE(x, 0) + y to COALESCE(x + y, 0)",
            lean_verdict="Unsound on nullable operands",
            lean_theorems=["rule09_unsound_nullable", "rule09_unsound_second_null", "rule09_sound_not_null"],
            original_sql=r9_orig,
            naive_rewrite_sql=r9_naive,
            engine_ground_truth={
                "counterexample_nullable": r9_null,
                "gated_not_null": r9_nn,
                "matches_lean_4": (
                    r9_null["meets_expected"]
                    and r9_null["sqlite_orig"] == [[1, 3], [2, None], [3, 6]]
                    and r9_null["sqlite_naive"] == [[1, 0], [2, 0], [3, 6]]
                    and r9_null["duckdb_orig"] == [[1, 3], [2, None], [3, 6]]
                    and r9_null["duckdb_naive"] == [[1, 0], [2, 0], [3, 6]]
                    and r9_nn["meets_expected"]
                ),
            },
            sqlglot_audit=run_sqlglot_suite(r9_orig, nullable_schema, not_null_schema, sq_r9, dk_r9),
            sqlglot_summary=(
                "Preserves semantics: leaves COALESCE(t.x, 0) + t.y untouched even with coalesce_simplification=True."
            ),
        )
    )

    r10_ddl_null = ["CREATE TABLE t (id INT, x INT);", "INSERT INTO t VALUES (1, 5), (2, NULL);"]
    r10_ddl_nn = ["CREATE TABLE t (id INT NOT NULL, x INT NOT NULL);", "INSERT INTO t VALUES (1, 5), (2, 7);"]
    r10_orig = "SELECT t.id FROM t WHERE t.x = t.x"
    r10_naive = "SELECT t.id FROM t WHERE TRUE"
    r10_null, sq_r10, dk_r10 = compare_engines(r10_ddl_null, r10_orig, r10_naive, expected="diverged")
    r10_nn, _, _ = compare_engines(r10_ddl_nn, r10_orig, r10_naive, expected="matched")
    results.append(
        build_rule_record(
            rule=10,
            name="WHERE x = x to WHERE TRUE",
            lean_verdict="Unsound on nullable column",
            lean_theorems=["rule10_unsound_nullable", "rule10_sound_not_null", "rule10_sound_not_null_where"],
            original_sql=r10_orig,
            naive_rewrite_sql=r10_naive,
            engine_ground_truth={
                "counterexample_nullable": r10_null,
                "gated_not_null": r10_nn,
                "matches_lean_4": (
                    r10_null["meets_expected"]
                    and r10_null["sqlite_orig"] == [[1]]
                    and r10_null["sqlite_naive"] == [[1], [2]]
                    and r10_null["duckdb_orig"] == [[1]]
                    and r10_null["duckdb_naive"] == [[1], [2]]
                    and r10_nn["meets_expected"]
                    and r10_nn["sqlite_orig"] == [[1], [2]]
                    and r10_nn["duckdb_orig"] == [[1], [2]]
                ),
            },
            sqlglot_audit=run_sqlglot_suite(r10_orig, nullable_schema, not_null_schema, sq_r10, dk_r10),
            sqlglot_summary="Preserves semantics: leaves t.x = t.x intact.",
        )
    )

    return results
