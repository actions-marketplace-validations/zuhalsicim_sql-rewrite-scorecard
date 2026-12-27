# Copyright 2026 Zuhal Karadavut
# SPDX-License-Identifier: Apache-2.0
"""Unit tests for Rule 9: COALESCE(x, 0) + y vs COALESCE(x + y, 0)."""

from __future__ import annotations

import sqlite3
import unittest

from sql_rewrite_scorecard.gate import scan_sql_text


def _scan(schema: str, query: str):
    conn = sqlite3.connect(":memory:")
    try:
        conn.executescript(schema)
        return scan_sql_text(conn, query, rules="rule09")
    finally:
        conn.close()


class TestRule09CoalesceAddition(unittest.TestCase):
    def test_both_not_null_allowed(self) -> None:
        schema = "CREATE TABLE t (x INT NOT NULL, y INT NOT NULL);"
        report = _scan(schema, "SELECT COALESCE(x, 0) + y FROM t;")
        self.assertEqual(len(report), 1)
        f = report[0]
        self.assertTrue(f.allowed)
        self.assertEqual(f.rule, "rule09")
        self.assertEqual(f.lean_theorem, "rule09_sound_not_null")

    def test_nullable_first_operand_blocked(self) -> None:
        schema = "CREATE TABLE t (x INT, y INT NOT NULL);"
        report = _scan(schema, "SELECT COALESCE(x, 0) + y FROM t;")
        self.assertEqual(len(report), 1)
        f = report[0]
        self.assertFalse(f.allowed)
        self.assertEqual(f.lean_theorem, "rule09_unsound_nullable")

    def test_nullable_second_operand_blocked(self) -> None:
        schema = "CREATE TABLE t (x INT NOT NULL, y INT);"
        report = _scan(schema, "SELECT COALESCE(x, 0) + y FROM t;")
        self.assertEqual(len(report), 1)
        f = report[0]
        self.assertFalse(f.allowed)
        self.assertEqual(f.lean_theorem, "rule09_unsound_second_null")

    def test_outer_join_null_extended_operand_blocked(self) -> None:
        schema = (
            "CREATE TABLE a (id INT NOT NULL, x INT NOT NULL);"
            "CREATE TABLE b (id INT NOT NULL, y INT NOT NULL);"
        )
        query = "SELECT COALESCE(a.x, 0) + b.y FROM a LEFT JOIN b ON a.id = b.id;"
        report = _scan(schema, query)
        self.assertEqual(len(report), 1)
        f = report[0]
        self.assertFalse(f.allowed)
        self.assertEqual(f.lean_theorem, "rule09_unsound_second_null")

    def test_null_literals_and_expressions_fail_closed(self) -> None:
        schema = "CREATE TABLE t (x INT NOT NULL, y INT NOT NULL);"
        r1 = _scan(schema, "SELECT COALESCE(NULL, 0) + y FROM t;")
        self.assertFalse(r1[0].allowed)
        self.assertEqual(r1[0].lean_theorem, "rule09_unsound_nullable")

        r2 = _scan(schema, "SELECT COALESCE(x, 0) + NULL FROM t;")
        self.assertFalse(r2[0].allowed)
        self.assertEqual(r2[0].lean_theorem, "rule09_unsound_second_null")

        r3 = _scan(schema, "SELECT COALESCE(x + 1, 0) + y FROM t;")
        self.assertFalse(r3[0].allowed)
        self.assertEqual(r3[0].lean_theorem, "rule09_unsound_nullable")


if __name__ == "__main__":
    unittest.main()
