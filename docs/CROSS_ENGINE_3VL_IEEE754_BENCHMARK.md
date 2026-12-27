# Cross-Engine SQL 3VL NULL Soundness, IEEE-754 Semantics & 100k-Row Benchmark

- **Generated (UTC):** `2026-12-27T13:37:26.295897+00:00`
- **Platform:** `Windows-11-10.0.26300-SP0` (`Python 3.12.10`)
- **Engines:** `sqlite3 3.49.1`, `duckdb 2.0.1`, `polars 2.2.0`, `datafusion 56.0.0`, `sqlglot 30.41.0`

## 1. Lean-4 3VL NULL Rewrite Soundness Matrix (10 Rules)

| Rule | Expected 3VL | sqlite3 | duckdb | polars | datafusion | SQLGlot Optimizer Safe |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| `R01_not_in_null_trap` | `UNSOUND` | `DIFF` (PASS) | `DIFF` (PASS) | `DIFF` (PASS) | `DIFF` (PASS) | `PASS` |
| `R02_eq_self_reflexivity` | `UNSOUND` | `DIFF` (PASS) | `DIFF` (PASS) | `DIFF` (PASS) | `DIFF` (PASS) | `PASS` |
| `R03_excluded_middle_or` | `UNSOUND` | `DIFF` (PASS) | `DIFF` (PASS) | `DIFF` (PASS) | `DIFF` (PASS) | `PASS` |
| `R04_count_star_vs_count_col` | `UNSOUND` | `DIFF` (PASS) | `DIFF` (PASS) | `DIFF` (PASS) | `DIFF` (PASS) | `PASS` |
| `R05_sum_all_null_vs_coalesce` | `UNSOUND` | `DIFF` (PASS) | `DIFF` (PASS) | `DIFF` (PASS) | `DIFF` (PASS) | `PASS` |
| `R06_demorgan_not_and` | `SOUND` | `EQ` (PASS) | `EQ` (PASS) | `EQ` (PASS) | `EQ` (PASS) | `PASS` |
| `R07_is_distinct_from_vs_neq` | `UNSOUND` | `DIFF` (PASS) | `DIFF` (PASS) | `DIFF` (PASS) | `DIFF` (PASS) | `PASS` |
| `R08_and_false_annihilation` | `SOUND` | `EQ` (PASS) | `EQ` (PASS) | `EQ` (PASS) | `EQ` (PASS) | `PASS` |
| `R09_or_true_absorption` | `SOUND` | `EQ` (PASS) | `EQ` (PASS) | `EQ` (PASS) | `EQ` (PASS) | `PASS` |
| `R10_case_negation_flip` | `UNSOUND` | `DIFF` (PASS) | `DIFF` (PASS) | `DIFF` (PASS) | `DIFF` (PASS) | `PASS` |

## 2. IEEE-754 `-0.0` / `+0.0` / `NaN` / `±Inf` / `NULL` Divergence Audit

Input vector: `['-0.0', '+0.0', 'NaN', 'NaN', '+Inf', '-Inf', 1.5, None]`

| Engine | `DISTINCT` count | `MIN(x)` | `MAX(x)` | `COUNT(DISTINCT x)` | Top-4 `ORDER BY x DESC` | Converts `NaN` to `NULL` |
| :--- | :---: | :---: | :---: | :---: | :--- | :---: |
| `sqlite3` | `5` | `-Inf` | `+Inf` | `4` | `['+Inf', 1.5, '+0.0', '+0.0']` | `True` |
| `duckdb` | `6` | `-Inf` | `NaN` | `5` | `['NaN', 'NaN', '+Inf', 1.5]` | `False` |
| `polars` | `6` | `-Inf` | `+Inf` | `5` | `[None, 'NaN', 'NaN', '+Inf']` | `False` |
| `datafusion` | `6` | `-Inf` | `NaN` | `5` | `[None, 'NaN', 'NaN', '+Inf']` | `False` |

### Key Cross-Engine IEEE-754 Findings
- **Top-K DESC divergence detected:** `True`
- **DISTINCT cardinality divergence detected:** `True`
- **`MAX(x)` divergence detected:** `True`

## 3. `100,000`-Row Analytical Aggregation + Top-20 Latency Benchmark

- **Cross-engine Top-20 group ID agreement:** `True`
- **Cross-engine result hash agreement:** `True`

| Engine | p50 (ms) | p95 (ms) | min (ms) | Throughput (rows/s @ p50) | Result Hash |
| :--- | :---: | :---: | :---: | :---: | :---: |
| `sqlite3` | `37.502` | `55.003` | `33.226` | `2,666,496` | `1a7ab94cc544d07b` |
| `duckdb` | `3.351` | `4.779` | `2.882` | `29,845,401` | `1a7ab94cc544d07b` |
| `polars` | `3.170` | `17.217` | `1.620` | `31,544,746` | `1a7ab94cc544d07b` |
| `datafusion` | `5.012` | `14.368` | `2.535` | `19,951,717` | `1a7ab94cc544d07b` |

## Reproducing
```bash
python benchmarks/cross_engine_3vl_ieee754_bench.py
pytest tests/test_cross_engine_3vl_ieee754.py
```
