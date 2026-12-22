# Copyright 2026 Zuhal Karadavut
# SPDX-License-Identifier: Apache-2.0

"""Rule 1 where NULL comes from a total row or from the query around the NOT IN."""

from __future__ import annotations

import unittest

from schema_gate import allow_not_in_to_not_exists, scan_sql_text

from tests._helpers import fetch_rows, load_db


class TestTotalRows(unittest.TestCase):
    def setUp(self) -> None:
        self.conn = load_db(
            [
                "CREATE TABLE t (a INT NOT NULL, b INT NOT NULL);",
                "INSERT INTO t VALUES (1, 1);",
                "CREATE TABLE o (x INT NOT NULL);",
                "INSERT INTO o VALUES (1), (2);",
                "CREATE TABLE m (x INT NOT NULL);",
            ]
        )
        self.addCleanup(self.conn.close)

    def verdicts(self, query: str) -> list[tuple[bool, str]]:
        return [(f.allowed, f.lean_theorem) for f in scan_sql_text(self.conn, query, rules="rule01")]

    def test_total_row_changes_the_result(self) -> None:
        # SQLite has no ROLLUP, so the total row is written out.
        rollup = "SELECT a FROM t GROUP BY a UNION ALL SELECT NULL"
        self.assertEqual(fetch_rows(self.conn, f"SELECT x FROM o WHERE x NOT IN ({rollup})"), [])
        self.assertEqual(
            fetch_rows(self.conn, f"SELECT x FROM o WHERE NOT EXISTS (SELECT 1 FROM ({rollup}) q WHERE q.a = o.x)"),
            [(2,)],
        )

    def test_total_row_in_the_subquery_is_blocked(self) -> None:
        for subquery in (
            "SELECT a FROM t GROUP BY ROLLUP (a)",
            "SELECT a FROM t GROUP BY CUBE (a)",
            "SELECT a FROM t GROUP BY GROUPING SETS ((a), ())",
            "SELECT a FROM t GROUP BY a WITH ROLLUP",
            "SELECT b FROM t UNION SELECT a FROM t GROUP BY ROLLUP (a)",
            "(SELECT b FROM t) UNION ALL (SELECT a FROM t GROUP BY ROLLUP (a))",
            "SELECT q.a FROM (SELECT a FROM t GROUP BY ROLLUP (a)) q",
            "WITH q AS (SELECT a FROM t GROUP BY ROLLUP (a)) SELECT a FROM q",
        ):
            with self.subTest(subquery=subquery):
                self.assertEqual(
                    self.verdicts(f"SELECT x FROM o WHERE x NOT IN ({subquery})"),
                    [(False, "rule01_unsound_nullable")],
                )

    def test_total_row_around_the_not_in_is_blocked(self) -> None:
        for query in (
            "SELECT a FROM t GROUP BY ROLLUP (a) HAVING a NOT IN (SELECT x FROM o)",
            "SELECT a, a NOT IN (SELECT x FROM o) FROM t GROUP BY ROLLUP (a)",
            "SELECT a FROM t GROUP BY ROLLUP (a) HAVING EXISTS (SELECT 1 FROM m WHERE t.a NOT IN (SELECT x FROM o))",
        ):
            with self.subTest(query=query):
                self.assertEqual(self.verdicts(query), [(False, "rule01_unsound_outer_null")])

    def test_queries_without_a_total_row_stay_allowed(self) -> None:
        for query in (
            "SELECT x FROM o WHERE x NOT IN (SELECT a FROM t GROUP BY a)",
            "SELECT a, COUNT(*) FROM t WHERE a NOT IN (SELECT x FROM o) GROUP BY ROLLUP (a)",
            "SELECT x FROM o WHERE x NOT IN (SELECT a FROM t WHERE EXISTS (SELECT 1 FROM m GROUP BY ROLLUP (m.x)))",
        ):
            with self.subTest(query=query):
                self.assertEqual(self.verdicts(query), [(True, "rule01_sound_not_null")])

    def test_union_of_parenthesized_branches_is_checked(self) -> None:
        query = "SELECT x FROM o WHERE x NOT IN ((SELECT b FROM t) UNION ALL (SELECT a FROM t))"
        self.assertEqual(self.verdicts(query), [(True, "rule01_sound_not_null")])
        # A list that starts with a scalar subquery is still a list.
        self.assertEqual(self.verdicts("SELECT x FROM o WHERE x NOT IN ((SELECT b FROM t), 2)"), [])

    def test_direct_call_reads_the_total_row_from_the_query(self) -> None:
        query = "SELECT x FROM o WHERE x NOT IN (SELECT a FROM t GROUP BY ROLLUP (a))"
        self.assertFalse(allow_not_in_to_not_exists(self.conn, "o", "x", "t", "a", query=query).allowed)

    def test_outer_join_around_a_nested_not_in_is_blocked_next_to_another_site(self) -> None:
        nested = "EXISTS (SELECT 1 FROM t WHERE m.x NOT IN (SELECT b FROM t))"
        source = "SELECT 1 FROM o LEFT JOIN m ON o.x = m.x WHERE"
        self.assertEqual(self.verdicts(f"{source} {nested}"), [(False, "rule01_unsound_outer_null")])
        self.assertEqual(
            self.verdicts(f"{source} o.x NOT IN (SELECT a FROM t) AND {nested}"),
            [(True, "rule01_sound_not_null"), (False, "rule01_unsound_outer_null")],
        )


if __name__ == "__main__":
    unittest.main()
