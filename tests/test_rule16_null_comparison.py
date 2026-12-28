# Copyright 2026 Zuhal Karadavut
# SPDX-License-Identifier: Apache-2.0

"""Unit tests for Rule 16: comparisons against literal NULL."""

from __future__ import annotations

import unittest

from schema_gate import scan_sql_text

from tests._helpers import multi_rule_schema_conn


class TestRule16NullComparison(unittest.TestCase):
    def setUp(self) -> None:
        self.conn = multi_rule_schema_conn()

    def tearDown(self) -> None:
        self.conn.close()

    def test_all_comparison_operators_blocked(self) -> None:
        for op in ("=", "<>", "!=", "<", "<=", ">", ">="):
            with self.subTest(op=op):
                findings = scan_sql_text(
                    self.conn,
                    f"SELECT m.note FROM m WHERE m.note {op} NULL",
                    rules="rule16",
                )
                self.assertEqual(len(findings), 1)
                self.assertFalse(findings[0].allowed)
                self.assertEqual(findings[0].rule, "rule16")

    def test_null_on_left_hand_side_blocked(self) -> None:
        findings = scan_sql_text(self.conn, "SELECT m.note FROM m WHERE NULL = m.note", rules="rule16")
        self.assertEqual(len(findings), 1)
        self.assertFalse(findings[0].allowed)

    def test_not_null_column_still_blocked(self) -> None:
        findings = scan_sql_text(self.conn, "SELECT m.x FROM m WHERE m.x = NULL", rules="rule16")
        self.assertEqual(len(findings), 1)
        self.assertFalse(findings[0].allowed)

    def test_is_null_and_is_not_null_not_flagged(self) -> None:
        for query in (
            "SELECT m.note FROM m WHERE m.note IS NULL",
            "SELECT m.note FROM m WHERE m.note IS NOT NULL",
        ):
            with self.subTest(query=query):
                self.assertEqual(scan_sql_text(self.conn, query, rules="rule16"), [])

    def test_update_set_null_ignored_but_where_flagged(self) -> None:
        self.assertEqual(
            scan_sql_text(self.conn, "UPDATE m SET note = NULL WHERE id = 1", rules="rule16"),
            [],
        )
        findings = scan_sql_text(self.conn, "UPDATE m SET note = NULL WHERE note = NULL", rules="rule16")
        self.assertEqual(len(findings), 1)
        self.assertFalse(findings[0].allowed)

    def test_having_and_case_when_flagged(self) -> None:
        self.assertEqual(
            len(
                scan_sql_text(self.conn, "SELECT m.note FROM m GROUP BY m.note HAVING COUNT(*) = NULL", rules="rule16")
            ),
            1,
        )
        self.assertEqual(
            len(
                scan_sql_text(
                    self.conn,
                    "SELECT CASE WHEN m.note = NULL THEN 1 ELSE 0 END FROM m",
                    rules="rule16",
                )
            ),
            1,
        )


if __name__ == "__main__":
    unittest.main()
