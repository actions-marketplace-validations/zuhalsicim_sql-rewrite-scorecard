# Copyright 2026 Zuhal Karadavut
# SPDX-License-Identifier: Apache-2.0

"""Tests for the cross-engine SQL 3VL NULL, IEEE-754, and 100k-row benchmark."""

from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "benchmarks") not in sys.path:
    sys.path.insert(0, str(ROOT / "benchmarks"))

_OPTIONAL_ENGINES = ("duckdb", "polars", "datafusion", "pyarrow", "sqlglot", "numpy")
_MISSING_ENGINES = [pkg for pkg in _OPTIONAL_ENGINES if importlib.util.find_spec(pkg) is None]

if not _MISSING_ENGINES:
    import cross_engine_3vl_ieee754_bench as bench  # noqa: E402
else:
    bench = None  # type: ignore[assignment]


@unittest.skipIf(bool(_MISSING_ENGINES), f"Optional benchmark engines not installed: {_MISSING_ENGINES}")
class TestCrossEngine3vlIeee754(unittest.TestCase):
    def test_3vl_rules_match_oracle_on_supported_engines(self) -> None:
        res = bench.run_3vl_rule_suite()
        summary = res["summary"]
        self.assertEqual(summary["total_rules"], 10)
        self.assertEqual(summary["expected_sound_count"], 3)
        self.assertEqual(summary["expected_unsound_count"], 7)

        for eng in ("sqlite3", "duckdb", "polars", "datafusion"):
            eng_sum = summary["per_engine_oracle_agreement"][eng]
            self.assertGreaterEqual(eng_sum["supported_rules"], 8)
            self.assertEqual(eng_sum["agreed_with_oracle"], eng_sum["supported_rules"])

    def test_ieee754_audit_detects_cross_engine_divergences(self) -> None:
        audit = bench.run_ieee754_semantics_audit()
        self.assertIs(audit["engines"]["sqlite3"]["converts_nan_to_null"], True)
        self.assertIs(audit["engines"]["duckdb"]["converts_nan_to_null"], False)
        self.assertIs(audit["divergences"]["has_topk_divergence"], True)
        self.assertIs(audit["divergences"]["has_distinct_count_divergence"], True)

    def test_latency_benchmark_agrees_across_engines_and_renders_markdown(self) -> None:
        lat = bench.run_100k_latency_benchmark(n_rows=5_000, warmup=1, repeats=3)
        self.assertIs(lat["all_top20_group_ids_match"], True)
        self.assertIs(lat["all_result_hashes_match"], True)
        for eng in ("sqlite3", "duckdb", "polars", "datafusion"):
            self.assertGreater(lat["engines"][eng]["p50_ms"], 0.0)
            self.assertGreater(lat["engines"][eng]["rows_per_sec_p50"], 0)

        report = bench.run_all(n_rows=5_000)
        md = bench.render_markdown(report)
        self.assertIn("Lean-4 3VL NULL Rewrite Soundness Matrix", md)
        self.assertIn("IEEE-754", md)


if __name__ == "__main__":
    unittest.main()
