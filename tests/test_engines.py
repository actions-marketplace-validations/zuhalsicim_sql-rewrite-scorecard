# Copyright 2026 Zuhal Karadavut
# SPDX-License-Identifier: Apache-2.0

"""The comparison must see a planted NULL bug, stay quiet without one, and shrink what it finds."""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "engines"))

from compare import FINDINGS, compare, result, shrink, sqlite  # noqa: E402


def null_is_zero(tables, nullable):
    """An engine with a bug: it stores NULL as 0."""
    return sqlite({name: [tuple(v or 0 for v in row) for row in rows] for name, rows in tables.items()}, nullable)


class CompareTest(unittest.TestCase):
    def test_an_engine_agrees_with_itself(self):
        counts, different = compare(sqlite, sqlite, seed=1, seconds=1, nullable=True)
        self.assertGreater(counts["same rows"], 100)
        self.assertEqual(different, {})

    def test_a_planted_bug_is_found_only_when_there_is_null(self):
        self.assertTrue(compare(null_is_zero, sqlite, seed=1, seconds=1, nullable=True)[1])
        self.assertEqual(compare(null_is_zero, sqlite, seed=1, seconds=1, nullable=False)[1], {})

    def test_shrink_leaves_only_the_rows_that_matter(self):
        query = "SELECT count(*) AS n FROM r WHERE r.a IS NULL"
        tables = {"r": [(1, 1, 1), (None, 1, 1), (2, 1, 1)], "s": [(1, 1, 1)]}
        smallest = shrink(tables, lambda t: result(null_is_zero(t, True), query) != result(sqlite(t, True), query))
        self.assertEqual(smallest, {"r": [(None, 1, 1)], "s": []})

    def test_sqlite_confirms_the_findings_it_can_run(self):
        confirmed = 0
        for finding in FINDINGS:
            if "ROLLUP" not in finding.query:  # SQLite has no grouping sets
                self.assertEqual(result(sqlite(finding.tables, True), finding.query), finding.right)
                confirmed += 1
        self.assertEqual(confirmed, 2)


if __name__ == "__main__":
    unittest.main()
