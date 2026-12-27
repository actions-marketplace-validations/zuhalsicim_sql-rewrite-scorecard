# Copyright 2026 Zuhal Karadavut
# SPDX-License-Identifier: Apache-2.0

"""Unit tests for Rule 1 detection of x <> ALL (...) and x != ALL (...) subqueries."""

from __future__ import annotations

import unittest

from schema_gate import scan_sql_text

from tests._helpers import load_db


class TestRule1NeqAll(unittest.TestCase):
    def _scan(self, ddl: list[str], sql: str):
        conn = load_db(ddl)
        try:
            return scan_sql_text(conn, sql, rules="rule01")
        finally:
            conn.close()

    def test_neq_all_blocks_nullable_subquery_and_nullable_outer(self) -> None:
        for op in ("<>", "!="):
            f_sub = self._scan(
                ["CREATE TABLE l (x INT NOT NULL);", "CREATE TABLE r (y INT);"],
                f"SELECT x FROM l WHERE x {op} ALL (SELECT y FROM r)",
            )
            self.assertEqual(len(f_sub), 1)
            self.assertFalse(f_sub[0].allowed)
            self.assertIn("r.y", f_sub[0].reason)

            f_lhs = self._scan(
                ["CREATE TABLE l (x INT);", "CREATE TABLE r (y INT NOT NULL);"],
                f"SELECT x FROM l WHERE x {op} ALL (SELECT y FROM r)",
            )
            self.assertEqual(len(f_lhs), 1)
            self.assertFalse(f_lhs[0].allowed)
            self.assertIn("l.x", f_lhs[0].reason)

    def test_neq_all_allows_when_both_not_null(self) -> None:
        ddl = ["CREATE TABLE l (x INT NOT NULL);", "CREATE TABLE r (y INT NOT NULL);"]
        for sql in (
            "SELECT x FROM l WHERE x <> ALL (SELECT y FROM r)",
            "SELECT x FROM l WHERE (l.x) != ALL (SELECT r.y FROM r)",
        ):
            findings = self._scan(ddl, sql)
            self.assertEqual(len(findings), 1)
            self.assertTrue(findings[0].allowed, findings[0].reason)

    def test_neq_all_blocks_outer_join_null_extension(self) -> None:
        ddl = [
            "CREATE TABLE s (id INT NOT NULL);",
            "CREATE TABLE m (id INT NOT NULL, x INT NOT NULL);",
            "CREATE TABLE r (id INT NOT NULL, y INT NOT NULL);",
        ]
        f_outer = self._scan(
            ddl,
            "SELECT s.id FROM s LEFT JOIN m ON s.id = m.id WHERE m.x <> ALL (SELECT y FROM r)",
        )
        self.assertEqual(len(f_outer), 1)
        self.assertFalse(f_outer[0].allowed)

        f_inner = self._scan(
            ddl,
            "SELECT m.x FROM m WHERE m.x != ALL (SELECT r.y FROM s LEFT JOIN r ON s.id = r.id)",
        )
        self.assertEqual(len(f_inner), 1)
        self.assertFalse(f_inner[0].allowed)

    def test_neq_all_blocks_unresolved_lhs_and_ignores_other_quantifiers(self) -> None:
        ddl = ["CREATE TABLE l (x INT NOT NULL);", "CREATE TABLE r (y INT);"]
        f_expr = self._scan(ddl, "SELECT x FROM l WHERE x + 1 <> ALL (SELECT y FROM r)")
        self.assertEqual(len(f_expr), 1)
        self.assertFalse(f_expr[0].allowed)

        for sql in (
            "SELECT x FROM l WHERE x = ALL (SELECT y FROM r)",
            "SELECT x FROM l WHERE x < ALL (SELECT y FROM r)",
            "SELECT x FROM l WHERE x <> ANY (SELECT y FROM r)",
            "SELECT x FROM l WHERE x <> ALL (1, 2)",
        ):
            self.assertEqual(self._scan(ddl, sql), [], f"unexpected finding for {sql!r}")
