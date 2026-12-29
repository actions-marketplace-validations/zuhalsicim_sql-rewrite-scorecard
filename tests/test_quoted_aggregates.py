# Copyright 2026 Zuhal Karadavut
# SPDX-License-Identifier: Apache-2.0

"""Quoted names for SQLite aggregate functions (issue #104)."""

from __future__ import annotations

import unittest

from schema_gate import scan_sql_text

from sql_rewrite_scorecard.tokens import is_word, tokenize_sql
from tests._helpers import fetch_rows, load_db


class TestQuotedAggregates(unittest.TestCase):
    def setUp(self) -> None:
        self.conn = load_db(
            [
                'CREATE TABLE payments (id INT NOT NULL, amount INT, "count" INT, "avg" INT);',
                "INSERT INTO payments VALUES (1, 500, 1, 1), (2, NULL, 2, 2), (3, 250, 3, 3);",
            ]
        )
        self.addCleanup(self.conn.close)

    def test_rule02_quoted_count(self) -> None:
        for name in ('"count"', '"COUNT"', '[count]', '`count`'):
            for arg, allowed, rows in (
                ("amount", False, [(2,)]),
                ("id", True, [(3,)]),
                ("*", None, [(3,)]),
                ("DISTINCT amount", None, [(2,)]),
            ):
                query = f"SELECT {name}({arg}) FROM payments"
                with self.subTest(query=query):
                    self.assertEqual(fetch_rows(self.conn, query), rows)
                    found = scan_sql_text(self.conn, query, rules="rule02")
                    self.assertEqual([item.allowed for item in found], [] if allowed is None else [allowed])

    def test_rule12_quoted_avg(self) -> None:
        for name in ('"avg"', '"AVG"', '[avg]', '`avg`'):
            for arg, allowed, rows in (
                ("amount", False, [(375.0,)]),
                ("id", True, [(2.0,)]),
                ("DISTINCT amount", None, [(375.0,)]),
            ):
                query = f"SELECT {name}({arg}) FROM payments"
                with self.subTest(query=query):
                    self.assertEqual(fetch_rows(self.conn, query), rows)
                    found = scan_sql_text(self.conn, query, rules="rule12")
                    self.assertEqual([item.allowed for item in found], [] if allowed is None else [allowed])

    def test_rule14_quoted_sum(self) -> None:
        for name in ('"sum"', '"SUM"', '[sum]', '`sum`'):
            for arg, allowed, rows in (
                ("amount + id", False, [(754,)]),
                ("id + id", True, [(12,)]),
                ("DISTINCT amount + id", None, [(754,)]),
            ):
                query = f"SELECT {name}({arg}) FROM payments"
                with self.subTest(query=query):
                    self.assertEqual(fetch_rows(self.conn, query), rows)
                    found = scan_sql_text(self.conn, query, rules="rule14")
                    self.assertEqual([item.allowed for item in found], [] if allowed is None else [allowed])

    def test_rule01_quoted_count_star_subquery(self) -> None:
        for name in ('"count"', '"COUNT"', '[count]', '`count`'):
            for column, allowed in (("id", True), ("amount", False)):
                query = f"SELECT id FROM payments WHERE {column} NOT IN (SELECT {name}(*) FROM payments)"
                with self.subTest(query=query):
                    expected = scan_sql_text(self.conn, query.replace(name, "COUNT"), rules="rule01")
                    found = scan_sql_text(self.conn, query, rules="rule01")
                    self.assertEqual([item.allowed for item in expected], [allowed])
                    self.assertEqual(
                        [(item.allowed, item.lean_theorem) for item in found],
                        [(item.allowed, item.lean_theorem) for item in expected],
                    )

    def test_quoted_identifiers_are_not_keywords_or_function_calls(self) -> None:
        self.assertFalse(is_word(tokenize_sql('"WHERE"'), 0, "WHERE"))
        self.assertFalse(is_word(tokenize_sql('"COUNT"'), 0, "COUNT"))
        query = 'SELECT "count", "avg", amount AS "COUNT" FROM payments'
        self.assertEqual(scan_sql_text(self.conn, query, rules="rule02,rule12"), [])


if __name__ == "__main__":
    unittest.main()
