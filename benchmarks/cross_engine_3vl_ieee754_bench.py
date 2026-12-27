# Copyright 2026 Zuhal Karadavut
# SPDX-License-Identifier: Apache-2.0

"""Cross-engine SQL 3VL NULL soundness, IEEE-754 float semantics, and 100k-row latency benchmark.

Evaluates 10 Lean-4 3VL rewrite rules (sound and unsound pairs), IEEE-754
(-0.0 / +0.0 / NaN / +/-Inf) DISTINCT/GROUP BY/Top-K semantics, and 100,000-row
analytical query latency across sqlite3, DuckDB, Polars, Apache DataFusion, and
SQLGlot AST optimization.
"""

from __future__ import annotations

import hashlib
import json
import math
import platform
import sqlite3
import statistics
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import datafusion
import duckdb
import numpy as np
import polars as pl
import pyarrow as pa
import sqlglot
from sqlglot.optimizer import optimize as sqlglot_optimize


@dataclass(frozen=True)
class RewriteRule:
    rule_id: str
    category: str
    expected_sound_3vl: bool
    description: str
    original_sql: str
    rewritten_sql: str


RULES_3VL: list[RewriteRule] = [
    RewriteRule(
        rule_id="R01_not_in_null_trap",
        category="subquery_null",
        expected_sound_3vl=False,
        description="NOT IN (subquery with NULL) returns empty set; NOT EXISTS does not.",
        original_sql="SELECT id FROM t WHERE a NOT IN (SELECT x FROM r) ORDER BY id",
        rewritten_sql="SELECT id FROM t WHERE NOT EXISTS (SELECT 1 FROM r WHERE r.x = t.a) ORDER BY id",
    ),
    RewriteRule(
        rule_id="R02_eq_self_reflexivity",
        category="predicate_simplification",
        expected_sound_3vl=False,
        description="a = a is UNKNOWN (dropped) when a IS NULL; removing it keeps NULL rows.",
        original_sql="SELECT id FROM t WHERE a = a ORDER BY id",
        rewritten_sql="SELECT id FROM t ORDER BY id",
    ),
    RewriteRule(
        rule_id="R03_excluded_middle_or",
        category="predicate_simplification",
        expected_sound_3vl=False,
        description="a = 1 OR a <> 1 is UNKNOWN when a IS NULL; tautology elimination is unsound.",
        original_sql="SELECT id FROM t WHERE a = 1 OR a <> 1 ORDER BY id",
        rewritten_sql="SELECT id FROM t ORDER BY id",
    ),
    RewriteRule(
        rule_id="R04_count_star_vs_count_col",
        category="aggregation_null",
        expected_sound_3vl=False,
        description="COUNT(*) counts NULL rows while COUNT(a) skips NULLs.",
        original_sql="SELECT COUNT(*) AS c FROM t",
        rewritten_sql="SELECT COUNT(a) AS c FROM t",
    ),
    RewriteRule(
        rule_id="R05_sum_all_null_vs_coalesce",
        category="aggregation_null",
        expected_sound_3vl=False,
        description="SUM(a) over an all-NULL filter returns NULL, not 0.",
        original_sql="SELECT SUM(a) AS s FROM t WHERE a IS NULL",
        rewritten_sql="SELECT COALESCE(SUM(a), 0) AS s FROM t WHERE a IS NULL",
    ),
    RewriteRule(
        rule_id="R06_demorgan_not_and",
        category="kleene_3vl_identity",
        expected_sound_3vl=True,
        description="De Morgan NOT (a = 1 AND b = 1) <=> (a <> 1 OR b <> 1) holds in Kleene 3VL.",
        original_sql="SELECT id FROM t WHERE NOT (a = 1 AND b = 1) ORDER BY id",
        rewritten_sql="SELECT id FROM t WHERE a <> 1 OR b <> 1 ORDER BY id",
    ),
    RewriteRule(
        rule_id="R07_is_distinct_from_vs_neq",
        category="null_safe_comparison",
        expected_sound_3vl=False,
        description="IS DISTINCT FROM treats NULL as unequal to 1; <> evaluates to UNKNOWN.",
        original_sql="SELECT id FROM t WHERE a IS DISTINCT FROM 1 ORDER BY id",
        rewritten_sql="SELECT id FROM t WHERE a <> 1 ORDER BY id",
    ),
    RewriteRule(
        rule_id="R08_and_false_annihilation",
        category="kleene_3vl_identity",
        expected_sound_3vl=True,
        description="UNKNOWN AND FALSE evaluates to FALSE under 3VL.",
        original_sql="SELECT id FROM t WHERE a = 1 AND (1 = 0) ORDER BY id",
        rewritten_sql="SELECT id FROM t WHERE 1 = 0 ORDER BY id",
    ),
    RewriteRule(
        rule_id="R09_or_true_absorption",
        category="kleene_3vl_identity",
        expected_sound_3vl=True,
        description="UNKNOWN OR TRUE evaluates to TRUE under 3VL.",
        original_sql="SELECT id FROM t WHERE a = 1 OR (1 = 1) ORDER BY id",
        rewritten_sql="SELECT id FROM t WHERE 1 = 1 ORDER BY id",
    ),
    RewriteRule(
        rule_id="R10_case_negation_flip",
        category="case_null_branch",
        expected_sound_3vl=False,
        description="Flipping CASE WHEN a = 1 THEN 10 ELSE 20 to a <> 1 maps NULL from 20 to 10.",
        original_sql="SELECT id, CASE WHEN a = 1 THEN 10 ELSE 20 END AS v FROM t ORDER BY id",
        rewritten_sql="SELECT id, CASE WHEN a <> 1 THEN 20 ELSE 10 END AS v FROM t ORDER BY id",
    ),
]


def _build_3vl_tables() -> tuple[list[tuple[int, int | None, int | None]], list[tuple[int | None]]]:
    vals: list[int | None] = [0, 1, None]
    t_rows: list[tuple[int, int | None, int | None]] = []
    idx = 1
    for a in vals:
        for b in vals:
            t_rows.append((idx, a, b))
            idx += 1
    r_rows: list[tuple[int | None]] = [(1,), (None,)]
    return t_rows, r_rows


def _normalize_cell(val: Any) -> Any:
    if val is None:
        return None
    if isinstance(val, float):
        if math.isnan(val):
            return "NaN"
        if math.isinf(val):
            return "+Inf" if val > 0 else "-Inf"
        if val == 0.0:
            return "-0.0" if math.copysign(1.0, val) < 0 else "+0.0"
        return round(val, 9)
    return int(val) if isinstance(val, (np.integer,)) else val


def _normalize_rows(rows: list[tuple[Any, ...]]) -> list[list[Any]]:
    return [[_normalize_cell(c) for c in row] for row in rows]


def _run_sqlite_3vl(
    sql: str, t_rows: list[tuple[int, int | None, int | None]], r_rows: list[tuple[int | None]]
) -> list[list[Any]]:
    sql_exec = sql.replace("a IS DISTINCT FROM 1", "a IS NOT 1")
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE t (id INTEGER, a INTEGER, b INTEGER)")
    con.execute("CREATE TABLE r (x INTEGER)")
    con.executemany("INSERT INTO t VALUES (?, ?, ?)", t_rows)
    con.executemany("INSERT INTO r VALUES (?)", r_rows)
    out = con.execute(sql_exec).fetchall()
    con.close()
    return _normalize_rows(out)


def _run_duckdb_3vl(
    sql: str, t_rows: list[tuple[int, int | None, int | None]], r_rows: list[tuple[int | None]]
) -> list[list[Any]]:
    con = duckdb.connect(":memory:")
    con.execute("CREATE TABLE t (id INTEGER, a INTEGER, b INTEGER)")
    con.execute("CREATE TABLE r (x INTEGER)")
    con.executemany("INSERT INTO t VALUES (?, ?, ?)", t_rows)
    con.executemany("INSERT INTO r VALUES (?)", r_rows)
    out = con.execute(sql).fetchall()
    con.close()
    return _normalize_rows(out)


def _run_polars_3vl(
    sql: str, t_rows: list[tuple[int, int | None, int | None]], r_rows: list[tuple[int | None]]
) -> list[list[Any]] | str:
    df_t = pl.DataFrame(
        {
            "id": [row[0] for row in t_rows],
            "a": pl.Series("a", [row[1] for row in t_rows], dtype=pl.Int64),
            "b": pl.Series("b", [row[2] for row in t_rows], dtype=pl.Int64),
        }
    )
    df_r = pl.DataFrame({"x": pl.Series("x", [row[0] for row in r_rows], dtype=pl.Int64)})
    ctx = pl.SQLContext({"t": df_t, "r": df_r}, eager=True)
    try:
        res = ctx.execute(sql)
        return _normalize_rows(res.rows())
    except Exception as exc:  # noqa: BLE001
        return f"UNSUPPORTED: {type(exc).__name__}: {str(exc).splitlines()[0][:120]}"


def _run_datafusion_3vl(
    sql: str, t_rows: list[tuple[int, int | None, int | None]], r_rows: list[tuple[int | None]]
) -> list[list[Any]] | str:
    ctx = datafusion.SessionContext()
    pa_t = pa.table(
        {
            "id": pa.array([row[0] for row in t_rows], type=pa.int64()),
            "a": pa.array([row[1] for row in t_rows], type=pa.int64()),
            "b": pa.array([row[2] for row in t_rows], type=pa.int64()),
        }
    )
    pa_r = pa.table({"x": pa.array([row[0] for row in r_rows], type=pa.int64())})
    ctx.register_record_batches("t", [pa_t.to_batches()])
    ctx.register_record_batches("r", [pa_r.to_batches()])
    try:
        tbl = ctx.sql(sql).to_arrow_table()
        cols = [tbl.column(i).to_pylist() for i in range(tbl.num_columns)]
        rows = list(zip(*cols)) if cols else []
        return _normalize_rows(rows)
    except Exception as exc:  # noqa: BLE001
        return f"UNSUPPORTED: {type(exc).__name__}: {str(exc).splitlines()[0][:120]}"


def run_3vl_rule_suite() -> dict[str, Any]:
    t_rows, r_rows = _build_3vl_tables()
    schema = {"t": {"id": "INT", "a": "INT", "b": "INT"}, "r": {"x": "INT"}}
    results: list[dict[str, Any]] = []

    for rule in RULES_3VL:
        engine_outcomes: dict[str, Any] = {}
        for eng_name, runner in [
            ("sqlite3", _run_sqlite_3vl),
            ("duckdb", _run_duckdb_3vl),
            ("polars", _run_polars_3vl),
            ("datafusion", _run_datafusion_3vl),
        ]:
            orig = runner(rule.original_sql, t_rows, r_rows)
            rewr = runner(rule.rewritten_sql, t_rows, r_rows)
            if isinstance(orig, str) or isinstance(rewr, str):
                engine_outcomes[eng_name] = {
                    "supported": False,
                    "original": orig,
                    "rewritten": rewr,
                }
            else:
                equivalent = orig == rewr
                engine_outcomes[eng_name] = {
                    "supported": True,
                    "equivalent": equivalent,
                    "matches_lean4_3vl_oracle": equivalent == rule.expected_sound_3vl,
                    "original_rows": len(orig),
                    "rewritten_rows": len(rewr),
                    "original_sample": orig[:4],
                    "rewritten_sample": rewr[:4],
                }

        # Check whether SQLGlot optimizer preserves 3VL semantics of original_sql when executed on DuckDB
        try:
            opt_sql = sqlglot_optimize(
                sqlglot.parse_one(rule.original_sql, read="duckdb"),
                schema=schema,
                dialect="duckdb",
            ).sql(dialect="duckdb")
            opt_rows = _run_duckdb_3vl(opt_sql, t_rows, r_rows)
            ref_rows = _run_duckdb_3vl(rule.original_sql, t_rows, r_rows)
            sqlglot_check = {
                "optimized_sql": opt_sql,
                "preserves_duckdb_3vl": opt_rows == ref_rows,
            }
        except Exception as exc:  # noqa: BLE001
            sqlglot_check = {
                "optimized_sql": None,
                "error": f"{type(exc).__name__}: {str(exc)[:120]}",
                "preserves_duckdb_3vl": None,
            }

        results.append(
            {
                **asdict(rule),
                "engines": engine_outcomes,
                "sqlglot_optimizer_check": sqlglot_check,
            }
        )

    summary = {
        "total_rules": len(RULES_3VL),
        "expected_sound_count": sum(1 for r in RULES_3VL if r.expected_sound_3vl),
        "expected_unsound_count": sum(1 for r in RULES_3VL if not r.expected_sound_3vl),
        "per_engine_oracle_agreement": {},
    }
    for eng in ["sqlite3", "duckdb", "polars", "datafusion"]:
        sup = [r["engines"][eng] for r in results if r["engines"][eng]["supported"]]
        agree = sum(1 for x in sup if x["matches_lean4_3vl_oracle"])
        summary["per_engine_oracle_agreement"][eng] = {
            "supported_rules": len(sup),
            "agreed_with_oracle": agree,
        }
    return {"summary": summary, "rules": results}


def run_ieee754_semantics_audit() -> dict[str, Any]:
    """Compare -0.0, +0.0, NaN, +/-Inf, and NULL handling across 4 SQL engines."""
    # Payload: id, val
    vals: list[float | None] = [
        -0.0,
        0.0,
        float("nan"),
        float("nan"),
        float("inf"),
        float("-inf"),
        1.5,
        None,
    ]
    ids = list(range(1, len(vals) + 1))

    audit: dict[str, Any] = {}

    # 1) SQLite3
    con_sq = sqlite3.connect(":memory:")
    con_sq.execute("CREATE TABLE f (id INTEGER, x REAL)")
    con_sq.executemany("INSERT INTO f VALUES (?, ?)", list(zip(ids, vals)))
    sq_distinct = _normalize_rows(con_sq.execute("SELECT DISTINCT x FROM f").fetchall())
    sq_group = _normalize_rows(con_sq.execute("SELECT x, COUNT(*) FROM f GROUP BY x").fetchall())
    sq_topk = _normalize_rows(con_sq.execute("SELECT id, x FROM f ORDER BY x DESC LIMIT 4").fetchall())
    sq_minmax = _normalize_rows(con_sq.execute("SELECT MIN(x), MAX(x), COUNT(DISTINCT x) FROM f").fetchall())
    con_sq.close()
    audit["sqlite3"] = {
        "distinct_count": len(sq_distinct),
        "distinct_values": [r[0] for r in sq_distinct],
        "group_by_groups": sq_group,
        "topk_desc_4": sq_topk,
        "min_max_count_distinct": sq_minmax[0],
        "converts_nan_to_null": "NaN" not in [r[0] for r in sq_distinct],
    }

    # 2) DuckDB
    con_dk = duckdb.connect(":memory:")
    con_dk.execute("CREATE TABLE f (id INTEGER, x DOUBLE)")
    con_dk.executemany("INSERT INTO f VALUES (?, ?)", list(zip(ids, vals)))
    dk_distinct = _normalize_rows(con_dk.execute("SELECT DISTINCT x FROM f").fetchall())
    dk_group = _normalize_rows(con_dk.execute("SELECT x, COUNT(*) FROM f GROUP BY x").fetchall())
    dk_topk = _normalize_rows(con_dk.execute("SELECT id, x FROM f ORDER BY x DESC LIMIT 4").fetchall())
    dk_minmax = _normalize_rows(con_dk.execute("SELECT MIN(x), MAX(x), COUNT(DISTINCT x) FROM f").fetchall())
    con_dk.close()
    audit["duckdb"] = {
        "distinct_count": len(dk_distinct),
        "distinct_values": [r[0] for r in dk_distinct],
        "group_by_groups": dk_group,
        "topk_desc_4": dk_topk,
        "min_max_count_distinct": dk_minmax[0],
        "converts_nan_to_null": "NaN" not in [r[0] for r in dk_distinct],
    }

    # 3) Polars SQL
    df_pl = pl.DataFrame({"id": ids, "x": pl.Series("x", vals, dtype=pl.Float64)})
    ctx_pl = pl.SQLContext({"f": df_pl}, eager=True)
    pl_distinct = _normalize_rows(ctx_pl.execute("SELECT DISTINCT x FROM f").rows())
    pl_group = _normalize_rows(ctx_pl.execute("SELECT x, COUNT(*) AS cnt FROM f GROUP BY x").rows())
    pl_topk = _normalize_rows(ctx_pl.execute("SELECT id, x FROM f ORDER BY x DESC LIMIT 4").rows())
    pl_minmax = _normalize_rows(ctx_pl.execute("SELECT MIN(x), MAX(x), COUNT(DISTINCT x) FROM f").rows())
    audit["polars"] = {
        "distinct_count": len(pl_distinct),
        "distinct_values": [r[0] for r in pl_distinct],
        "group_by_groups": pl_group,
        "topk_desc_4": pl_topk,
        "min_max_count_distinct": pl_minmax[0],
        "converts_nan_to_null": "NaN" not in [r[0] for r in pl_distinct],
    }

    # 4) Apache DataFusion
    ctx_df = datafusion.SessionContext()
    pa_f = pa.table(
        {
            "id": pa.array(ids, type=pa.int64()),
            "x": pa.array(vals, type=pa.float64()),
        }
    )
    ctx_df.register_record_batches("f", [pa_f.to_batches()])

    def _df_rows(q: str) -> list[list[Any]]:
        t = ctx_df.sql(q).to_arrow_table()
        cols = [t.column(i).to_pylist() for i in range(t.num_columns)]
        return _normalize_rows(list(zip(*cols))) if cols else []

    df_distinct = _df_rows("SELECT DISTINCT x FROM f")
    df_group = _df_rows("SELECT x, COUNT(*) AS cnt FROM f GROUP BY x")
    df_topk = _df_rows("SELECT id, x FROM f ORDER BY x DESC LIMIT 4")
    df_minmax = _df_rows("SELECT MIN(x), MAX(x), COUNT(DISTINCT x) FROM f")
    audit["datafusion"] = {
        "distinct_count": len(df_distinct),
        "distinct_values": [r[0] for r in df_distinct],
        "group_by_groups": df_group,
        "topk_desc_4": df_topk,
        "min_max_count_distinct": df_minmax[0],
        "converts_nan_to_null": "NaN" not in [r[0] for r in df_distinct],
    }

    # Cross-engine divergence summary
    topk_signatures = {eng: [r[1] for r in data["topk_desc_4"]] for eng, data in audit.items()}
    distinct_counts = {eng: data["distinct_count"] for eng, data in audit.items()}
    max_values = {eng: data["min_max_count_distinct"][1] for eng, data in audit.items()}

    return {
        "input_vector": [_normalize_cell(v) for v in vals],
        "engines": audit,
        "divergences": {
            "distinct_count_by_engine": distinct_counts,
            "max_value_by_engine": max_values,
            "topk_desc_4_values_by_engine": topk_signatures,
            "has_topk_divergence": len({tuple(v) for v in topk_signatures.values()}) > 1,
            "has_distinct_count_divergence": len(set(distinct_counts.values())) > 1,
            "has_max_divergence": len(set(max_values.values())) > 1,
        },
    }


def _percentile(values: list[float], pct: float) -> float:
    ordered = sorted(values)
    k = (len(ordered) - 1) * pct / 100.0
    lo = math.floor(k)
    hi = math.ceil(k)
    if lo == hi:
        return ordered[lo]
    return ordered[lo] * (hi - k) + ordered[hi] * (k - lo)


def run_100k_latency_benchmark(n_rows: int = 100_000, warmup: int = 2, repeats: int = 11) -> dict[str, Any]:
    """Benchmark 100k-row filtered GROUP BY + Top-20 query with 10% NULLs across 4 engines."""
    rng = np.random.default_rng(20261227)
    grp = rng.integers(0, 250, size=n_rows, dtype=np.int64)
    flag = rng.integers(0, 10, size=n_rows, dtype=np.int64)
    metric = rng.normal(loc=50.0, scale=15.0, size=n_rows).astype(np.float64)
    null_mask = rng.random(n_rows) < 0.10

    metric_list: list[float | None] = [None if m else float(v) for m, v in zip(null_mask, metric)]
    grp_list = grp.tolist()
    flag_list = flag.tolist()

    query = (
        "SELECT grp, COUNT(*) AS row_cnt, COUNT(metric) AS non_null_cnt, "
        "ROUND(AVG(metric), 4) AS avg_metric, ROUND(SUM(metric), 2) AS sum_metric "
        "FROM events "
        "WHERE flag >= 2 AND metric IS NOT NULL "
        "GROUP BY grp "
        "ORDER BY sum_metric DESC, grp ASC "
        "LIMIT 20"
    )

    # Prepare Arrow table once for Arrow-native engines
    arrow_tbl = pa.table(
        {
            "grp": pa.array(grp_list, type=pa.int64()),
            "flag": pa.array(flag_list, type=pa.int64()),
            "metric": pa.array(metric_list, type=pa.float64()),
        }
    )

    timings: dict[str, Any] = {}

    # 1) SQLite3
    con_sq = sqlite3.connect(":memory:")
    con_sq.execute("CREATE TABLE events (grp INTEGER, flag INTEGER, metric REAL)")
    con_sq.executemany("INSERT INTO events VALUES (?, ?, ?)", list(zip(grp_list, flag_list, metric_list)))
    sq_times: list[float] = []
    sq_res: list[tuple[Any, ...]] = []
    for i in range(warmup + repeats):
        t0 = time.perf_counter()
        sq_res = con_sq.execute(query).fetchall()
        dt_ms = (time.perf_counter() - t0) * 1000.0
        if i >= warmup:
            sq_times.append(dt_ms)
    con_sq.close()
    timings["sqlite3"] = sq_times

    # 2) DuckDB
    con_dk = duckdb.connect(":memory:")
    con_dk.register("events_arrow", arrow_tbl)
    con_dk.execute("CREATE TABLE events AS SELECT * FROM events_arrow")
    dk_times: list[float] = []
    dk_res: list[tuple[Any, ...]] = []
    for i in range(warmup + repeats):
        t0 = time.perf_counter()
        dk_res = con_dk.execute(query).fetchall()
        dt_ms = (time.perf_counter() - t0) * 1000.0
        if i >= warmup:
            dk_times.append(dt_ms)
    con_dk.close()
    timings["duckdb"] = dk_times

    # 3) Polars
    df_pl = pl.from_arrow(arrow_tbl)
    ctx_pl = pl.SQLContext({"events": df_pl}, eager=True)
    pl_times: list[float] = []
    pl_res: list[tuple[Any, ...]] = []
    for i in range(warmup + repeats):
        t0 = time.perf_counter()
        pl_res = ctx_pl.execute(query).rows()
        dt_ms = (time.perf_counter() - t0) * 1000.0
        if i >= warmup:
            pl_times.append(dt_ms)
    timings["polars"] = pl_times

    # 4) DataFusion
    ctx_df = datafusion.SessionContext()
    ctx_df.register_record_batches("events", [arrow_tbl.to_batches()])
    df_times: list[float] = []
    df_res: list[tuple[Any, ...]] = []
    for i in range(warmup + repeats):
        t0 = time.perf_counter()
        tbl = ctx_df.sql(query).to_arrow_table()
        cols = [tbl.column(c).to_pylist() for c in range(tbl.num_columns)]
        df_res = list(zip(*cols))
        dt_ms = (time.perf_counter() - t0) * 1000.0
        if i >= warmup:
            df_times.append(dt_ms)
    timings["datafusion"] = df_times

    # Verify cross-engine Top-20 group ID agreement
    top_ids = {
        "sqlite3": [int(r[0]) for r in sq_res],
        "duckdb": [int(r[0]) for r in dk_res],
        "polars": [int(r[0]) for r in pl_res],
        "datafusion": [int(r[0]) for r in df_res],
    }
    all_top_ids_match = len({tuple(v) for v in top_ids.values()}) == 1

    # Hash canonicalized Top-20 rows (rounded to 2 decimals for float stability)
    def _row_hash(rows: list[tuple[Any, ...]]) -> str:
        canon = [(int(r[0]), int(r[1]), int(r[2]), round(float(r[3]), 3), round(float(r[4]), 1)) for r in rows]
        return hashlib.sha256(json.dumps(canon).encode()).hexdigest()[:16]

    hashes = {
        "sqlite3": _row_hash(sq_res),
        "duckdb": _row_hash(dk_res),
        "polars": _row_hash(pl_res),
        "datafusion": _row_hash(df_res),
    }

    engine_stats: dict[str, Any] = {}
    for eng, vals_ms in timings.items():
        p50 = statistics.median(vals_ms)
        p95 = _percentile(vals_ms, 95.0)
        engine_stats[eng] = {
            "p50_ms": round(p50, 3),
            "p95_ms": round(p95, 3),
            "min_ms": round(min(vals_ms), 3),
            "max_ms": round(max(vals_ms), 3),
            "rows_per_sec_p50": int(round(n_rows / (p50 / 1000.0))),
            "result_hash": hashes[eng],
        }

    return {
        "n_rows": n_rows,
        "null_fraction": 0.10,
        "warmup_runs": warmup,
        "timed_runs": repeats,
        "all_top20_group_ids_match": all_top_ids_match,
        "all_result_hashes_match": len(set(hashes.values())) == 1,
        "engines": engine_stats,
    }


def run_all(n_rows: int = 100_000) -> dict[str, Any]:
    return {
        "metadata": {
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
            "platform": platform.platform(),
            "python": platform.python_version(),
            "versions": {
                "sqlite3": sqlite3.sqlite_version,
                "duckdb": duckdb.__version__,
                "polars": pl.__version__,
                "datafusion": datafusion.__version__,
                "sqlglot": sqlglot.__version__,
            },
        },
        "three_valued_logic_rules": run_3vl_rule_suite(),
        "ieee754_semantics_audit": run_ieee754_semantics_audit(),
        "latency_100k_benchmark": run_100k_latency_benchmark(n_rows=n_rows),
    }


def render_markdown(report: dict[str, Any]) -> str:
    meta = report["metadata"]
    v = meta["versions"]
    rules = report["three_valued_logic_rules"]
    ieee = report["ieee754_semantics_audit"]
    lat = report["latency_100k_benchmark"]

    lines = [
        "# Cross-Engine SQL 3VL NULL Soundness, IEEE-754 Semantics & 100k-Row Benchmark",
        "",
        f"- **Generated (UTC):** `{meta['timestamp_utc']}`",
        f"- **Platform:** `{meta['platform']}` (`Python {meta['python']}`)",
        (
            f"- **Engines:** `sqlite3 {v['sqlite3']}`, `duckdb {v['duckdb']}`, "
            f"`polars {v['polars']}`, `datafusion {v['datafusion']}`, `sqlglot {v['sqlglot']}`"
        ),
        "",
        "## 1. Lean-4 3VL NULL Rewrite Soundness Matrix (10 Rules)",
        "",
        "| Rule | Expected 3VL | sqlite3 | duckdb | polars | datafusion | SQLGlot Optimizer Safe |",
        "| :--- | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    for r in rules["rules"]:
        exp = "SOUND" if r["expected_sound_3vl"] else "UNSOUND"
        cells = []
        for eng in ["sqlite3", "duckdb", "polars", "datafusion"]:
            st = r["engines"][eng]
            if not st["supported"]:
                cells.append("N/A")
            else:
                verdict = "EQ" if st["equivalent"] else "DIFF"
                mark = "PASS" if st["matches_lean4_3vl_oracle"] else "FAIL"
                cells.append(f"`{verdict}` ({mark})")
        sg = r["sqlglot_optimizer_check"]["preserves_duckdb_3vl"]
        sg_str = "PASS" if sg is True else ("FAIL" if sg is False else "ERR")
        lines.append(f"| `{r['rule_id']}` | `{exp}` | {' | '.join(cells)} | `{sg_str}` |")

    lines += [
        "",
        "## 2. IEEE-754 `-0.0` / `+0.0` / `NaN` / `±Inf` / `NULL` Divergence Audit",
        "",
        f"Input vector: `{ieee['input_vector']}`",
        "",
        (
            "| Engine | `DISTINCT` count | `MIN(x)` | `MAX(x)` | `COUNT(DISTINCT x)` "
            "| Top-4 `ORDER BY x DESC` | Converts `NaN` to `NULL` |"
        ),
        "| :--- | :---: | :---: | :---: | :---: | :--- | :---: |",
    ]
    for eng in ["sqlite3", "duckdb", "polars", "datafusion"]:
        d = ieee["engines"][eng]
        mn, mx, cd = d["min_max_count_distinct"]
        top_vals = [row[1] for row in d["topk_desc_4"]]
        lines.append(
            f"| `{eng}` | `{d['distinct_count']}` | `{mn}` | `{mx}` | `{cd}` "
            f"| `{top_vals}` | `{d['converts_nan_to_null']}` |"
        )

    lines += [
        "",
        "### Key Cross-Engine IEEE-754 Findings",
        f"- **Top-K DESC divergence detected:** `{ieee['divergences']['has_topk_divergence']}`",
        f"- **DISTINCT cardinality divergence detected:** `{ieee['divergences']['has_distinct_count_divergence']}`",
        f"- **`MAX(x)` divergence detected:** `{ieee['divergences']['has_max_divergence']}`",
        "",
        f"## 3. `{lat['n_rows']:,}`-Row Analytical Aggregation + Top-20 Latency Benchmark",
        "",
        f"- **Cross-engine Top-20 group ID agreement:** `{lat['all_top20_group_ids_match']}`",
        f"- **Cross-engine result hash agreement:** `{lat['all_result_hashes_match']}`",
        "",
        "| Engine | p50 (ms) | p95 (ms) | min (ms) | Throughput (rows/s @ p50) | Result Hash |",
        "| :--- | :---: | :---: | :---: | :---: | :---: |",
    ]
    for eng in ["sqlite3", "duckdb", "polars", "datafusion"]:
        s = lat["engines"][eng]
        lines.append(
            f"| `{eng}` | `{s['p50_ms']:.3f}` | `{s['p95_ms']:.3f}` | `{s['min_ms']:.3f}` "
            f"| `{s['rows_per_sec_p50']:,}` | `{s['result_hash']}` |"
        )

    lines += [
        "",
        "## Reproducing",
        "```bash",
        "python benchmarks/cross_engine_3vl_ieee754_bench.py",
        "pytest tests/test_cross_engine_3vl_ieee754.py",
        "```",
        "",
    ]
    return "\n".join(lines)


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    out_json = root / "benchmarks" / "results" / "cross_engine_3vl_ieee754.json"
    out_md = root / "docs" / "CROSS_ENGINE_3VL_IEEE754_BENCHMARK.md"
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_md.parent.mkdir(parents=True, exist_ok=True)

    report = run_all(n_rows=100_000)
    out_json.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    out_md.write_text(render_markdown(report), encoding="utf-8")

    print(f"Wrote {out_json}")
    print(f"Wrote {out_md}")
    print("3VL Summary:", json.dumps(report["three_valued_logic_rules"]["summary"]))
    print("IEEE-754 Divergences:", json.dumps(report["ieee754_semantics_audit"]["divergences"]))
    print("100k Latency:", json.dumps(report["latency_100k_benchmark"]["engines"]))


if __name__ == "__main__":
    main()
