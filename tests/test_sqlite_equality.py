# Copyright 2026 Zuhal Karadavut
# SPDX-License-Identifier: Apache-2.0

import sqlite3
import unittest
from contextlib import closing

from schema_gate import scan_sql_text


class SQLiteEqualityTests(unittest.TestCase):
    def test_double_equals_has_the_same_null_behavior_as_equals(self):
        with closing(sqlite3.connect(":memory:")) as conn:
            conn.execute("CREATE TABLE t(x INT)")
            conn.execute("INSERT INTO t VALUES(NULL), (2)")
            for rule, predicate in (
                ("rule10", "x == x"),
                ("rule16", "x == NULL"),
                ("rule04", "x == 2 OR x != 2"),
            ):
                with self.subTest(rule=rule):
                    sql = f"SELECT x FROM t WHERE {predicate}"
                    ordinary = sql.replace("==", "=")
                    self.assertEqual(conn.execute(sql).fetchall(), conn.execute(ordinary).fetchall())
                    expected, = scan_sql_text(conn, ordinary, rules=rule)
                    self.assertFalse(expected.allowed)
                    actual, = scan_sql_text(conn, sql, rules=rule)
                    self.assertEqual(actual.reason, expected.reason)
                    self.assertFalse(actual.allowed)
                    self.assertIn("==", actual.query)

    def test_preserves_equals_in_string_literals(self):
        with closing(sqlite3.connect(":memory:")) as conn:
            sql = "SELECT 1 WHERE '==' = NULL"
            finding, = scan_sql_text(conn, sql, rules="rule16")
            self.assertEqual(finding.outer_column, "'=='")
