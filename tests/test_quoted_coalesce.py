# Copyright 2026 Zuhal Karadavut
# SPDX-License-Identifier: Apache-2.0

import sqlite3
import unittest
from contextlib import closing

from schema_gate import scan_sql_text


class QuotedCoalesceTests(unittest.TestCase):
    def test_quoted_call_matches_bare_call(self):
        with closing(sqlite3.connect(":memory:")) as conn:
            conn.execute("CREATE TABLE t(x INT, y INT NOT NULL)")
            conn.execute("INSERT INTO t VALUES(NULL, 5)")
            for name in ('"CoAlEsCe"', '[coalesce]', '`coalesce`'):
                with self.subTest(name=name):
                    sql = f"SELECT {name}(x, 0) + y FROM t"
                    self.assertEqual(conn.execute(sql).fetchone(), (5,))
                    self.assertEqual(conn.execute(f"SELECT {name}(x + y, 0) FROM t").fetchone(), (0,))
                    finding, = scan_sql_text(conn, sql, rules="rule09")
                    self.assertFalse(finding.allowed)

    def test_quoted_column_is_not_a_call(self):
        with closing(sqlite3.connect(":memory:")) as conn:
            conn.execute('CREATE TABLE t("coalesce" INT, y INT)')
            self.assertEqual(scan_sql_text(conn, 'SELECT "coalesce" + y FROM t', rules="rule09"), [])
