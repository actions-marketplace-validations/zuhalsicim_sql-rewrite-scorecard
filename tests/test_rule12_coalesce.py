# Copyright 2026 Zuhal Karadavut
# SPDX-License-Identifier: Apache-2.0

"""Rule 12 accepts AVG over COALESCE/IFNULL with a non-NULL fallback (issue #134)."""

from __future__ import annotations

import unittest

from schema_gate import scan_sql_text

from tests._helpers import fetch_rows, load_db

JOIN = "FROM s LEFT JOIN m ON s.id = m.id"


class TestRule12NonNullFallback(unittest.TestCase):
    def setUp(self) -> None:
        self.conn = load_db(
            [
                "CREATE TABLE s (id INT NOT NULL);",
                "INSERT INTO s VALUES (1), (2);",
                "CREATE TABLE m (id INT NOT NULL, x INT NOT NULL, y INT);",
                "INSERT INTO m VALUES (1, 10, 4), (1, 20, NULL);",
                'CREATE TABLE k ("FALSE" INT, "TRUE" INT);',
                "INSERT INTO k VALUES (NULL, NULL), (2, 2);",
            ]
        )
        self.addCleanup(self.conn.close)

    def test_nonnull_fallback_is_not_blocked(self) -> None:
        for arg, source in (
            ("COALESCE(y, 0)", "FROM m"),
            ("IFNULL(y, 0)", "FROM m"),
            ("coalesce(y, -1)", "FROM m"),
            ("COALESCE(y, NULL, 0)", "FROM m"),
            ("(COALESCE(y, (0)))", "FROM m"),
            ("ALL IFNULL(y, 0)", "FROM m"),
            ("COALESCE(m.x, 0)", JOIN),
            ("IFNULL(m.x, 0)", JOIN),
            ("COALESCE(y, 0)", "FROM m WHERE 0"),
        ):
            expr = arg.removeprefix("ALL ")
            with self.subTest(arg=arg, source=source):
                query = f"SELECT AVG({arg}) {source}"
                rewrite = f"SELECT SUM({expr}) * 1.0 / COUNT(*) {source}"
                self.assertEqual(fetch_rows(self.conn, query), fetch_rows(self.conn, rewrite))
                self.assertEqual(scan_sql_text(self.conn, query, rules="rule12"), [])

    def test_unverified_argument_stays_blocked(self) -> None:
        for arg, table in (
            ("COALESCE(y, NULL)", "m"),
            ("IFNULL(y, NULL)", "m"),
            ("COALESCE(y, y)", "m"),
            ("IFNULL(0, y)", "m"),
            ("COALESCE(y, 0) + y", "m"),
            ('COALESCE("FALSE", "TRUE")', "k"),
        ):
            query = f"SELECT AVG({arg}) FROM {table}"
            with self.subTest(query=query):
                found = scan_sql_text(self.conn, query, rules="rule12")
                self.assertEqual([item.allowed for item in found], [False])


if __name__ == "__main__":
    unittest.main()
