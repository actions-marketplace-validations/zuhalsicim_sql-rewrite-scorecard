# Copyright 2026 Zuhal Karadavut
# SPDX-License-Identifier: Apache-2.0

"""Regression tests for enclosing scope in subquery rules and per-statement parse isolation."""

from __future__ import annotations

import sqlite3
import unittest

from schema_gate import scan_sql_text


def _issue_114_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.executescript(
        """
        CREATE TABLE users (id INTEGER NOT NULL, org_id INTEGER);
        CREATE TABLE orders (id INTEGER NOT NULL, user_id INTEGER NOT NULL, amount INTEGER);
        """
    )
    return conn


class TestSubqueryScopeAndParseErrors(unittest.TestCase):
    def setUp(self) -> None:
        self.conn = _issue_114_conn()

    def tearDown(self) -> None:
        self.conn.close()

    def test_rule02_correlated_outer_column_stays_blocked_with_local_positive_control(self) -> None:
        self.conn.execute("INSERT INTO users (id, org_id) VALUES (1, 10), (2, 20)")
        self.conn.execute("INSERT INTO orders (id, user_id, amount) VALUES (10, 1, 5)")

        outer_count = self.conn.execute("SELECT (SELECT COUNT(u.id) FROM orders o) FROM users u").fetchall()
        star_count = self.conn.execute("SELECT (SELECT COUNT(*) FROM orders o) FROM users u").fetchall()
        local_count = self.conn.execute("SELECT (SELECT COUNT(o.id) FROM orders o) FROM users u").fetchall()
        self.assertEqual(outer_count, [(2,)])
        self.assertEqual(star_count, [(1,), (1,)])
        self.assertEqual(local_count, [(1,), (1,)])

        blocked = scan_sql_text(
            self.conn,
            "SELECT (SELECT COUNT(u.id) FROM orders o) FROM users u",
            rules="rule02",
        )
        self.assertEqual(len(blocked), 1)
        self.assertFalse(blocked[0].allowed)
        self.assertEqual(blocked[0].rule, "rule02")
        self.assertEqual(blocked[0].lean_theorem, "rule02_unsound_nullable")
        self.assertIn("enclosing query", blocked[0].reason)

        allowed = scan_sql_text(
            self.conn,
            "SELECT (SELECT COUNT(o.id) FROM orders o) FROM users u",
            rules="rule02",
        )
        self.assertEqual(len(allowed), 1)
        self.assertTrue(allowed[0].allowed)
        self.assertEqual(allowed[0].rule, "rule02")
        self.assertEqual(allowed[0].lean_theorem, "rule02_sound_not_null")

    def test_rule02_issue_114_nested_scalar_count_blocked(self) -> None:
        sql = (
            "SELECT u.id FROM users u WHERE EXISTS ("
            "SELECT 1 FROM orders o WHERE o.user_id = u.id AND (SELECT COUNT(u.org_id)) >= 0"
            ")"
        )
        findings = scan_sql_text(self.conn, sql, rules="rule02")
        self.assertEqual(len(findings), 1)
        self.assertFalse(findings[0].allowed)
        self.assertEqual(findings[0].rule, "rule02")

    def test_enclosing_scope_passed_to_rule05_rule07_rule09_rule12_rule13_rule14(self) -> None:
        cases = (
            (
                "rule05",
                "SELECT u.id FROM users u WHERE EXISTS "
                "(SELECT 1 FROM users v LEFT JOIN orders o ON o.user_id = v.id WHERE o.amount = 10)",
                False,
            ),
            (
                "rule07",
                "SELECT u.id FROM users u WHERE EXISTS "
                "(SELECT 1 FROM orders o WHERE o.id NOT IN (u.org_id, 1))",
                False,
            ),
            (
                "rule09",
                "SELECT u.id FROM users u WHERE EXISTS "
                "(SELECT 1 FROM orders o WHERE COALESCE(u.org_id, 0) + o.user_id > 0)",
                False,
            ),
            (
                "rule09",
                "SELECT u.id FROM users u WHERE EXISTS "
                "(SELECT 1 FROM orders o WHERE COALESCE(u.id, 0) + o.user_id > 0)",
                True,
            ),
            (
                "rule12",
                "SELECT u.id FROM users u WHERE EXISTS "
                "(SELECT 1 FROM orders o GROUP BY o.user_id HAVING AVG(u.org_id) > 0)",
                False,
            ),
            (
                "rule13",
                "SELECT u.id FROM users u WHERE "
                "(SELECT o.id FROM orders o WHERE o.user_id = u.id ORDER BY o.id ASC LIMIT 1) > 0",
                True,
            ),
            (
                "rule14",
                "SELECT u.id FROM users u WHERE EXISTS "
                "(SELECT 1 FROM orders o GROUP BY o.user_id HAVING SUM(u.org_id + o.user_id) > 0)",
                False,
            ),
            (
                "rule14",
                "SELECT u.id FROM users u WHERE EXISTS "
                "(SELECT 1 FROM orders o GROUP BY o.user_id HAVING SUM(o.id + o.user_id) > 0)",
                True,
            ),
        )
        for rule, sql, expected_allowed in cases:
            with self.subTest(rule=rule, expected_allowed=expected_allowed):
                findings = scan_sql_text(self.conn, sql, rules=rule)
                self.assertEqual(len(findings), 1)
                self.assertEqual(findings[0].rule, rule)
                self.assertEqual(findings[0].allowed, expected_allowed)

        # rule07 emits no finding when every list element (including correlated u.id) is NOT NULL
        self.assertEqual(
            scan_sql_text(
                self.conn,
                "SELECT u.id FROM users u WHERE EXISTS (SELECT 1 FROM orders o WHERE o.id NOT IN (u.id, 1))",
                rules="rule07",
            ),
            [],
        )

    def test_rule12_and_rule14_enclosing_aggregates_stay_blocked_with_local_controls(self) -> None:
        self.conn.execute("INSERT INTO users (id, org_id) VALUES (1, 10), (2, 20)")
        self.conn.execute("INSERT INTO orders (id, user_id, amount) VALUES (10, 1, 5)")

        self.assertEqual(self.conn.execute("SELECT (SELECT AVG(u.id) FROM orders o) FROM users u").fetchall(), [(1.5,)])
        self.assertEqual(
            self.conn.execute(
                "SELECT (SELECT CAST(SUM(u.id) AS REAL) / COUNT(*) FROM orders o) FROM users u"
            ).fetchall(),
            [(3.0,)],
        )
        self.assertEqual(
            self.conn.execute("SELECT (SELECT SUM(o.id + u.id) FROM orders o) FROM users u").fetchall(),
            [(11,), (12,)],
        )
        self.assertEqual(
            self.conn.execute("SELECT (SELECT SUM(o.id) + SUM(u.id) FROM orders o) FROM users u").fetchall(),
            [(13,)],
        )

        r12_blocked = scan_sql_text(self.conn, "SELECT (SELECT AVG(u.id) FROM orders o) FROM users u", rules="rule12")
        self.assertEqual(len(r12_blocked), 1)
        self.assertFalse(r12_blocked[0].allowed)
        self.assertEqual(r12_blocked[0].lean_theorem, "rule12_unsound_nullable")

        r12_allowed = scan_sql_text(self.conn, "SELECT (SELECT AVG(o.id) FROM orders o) FROM users u", rules="rule12")
        self.assertEqual(len(r12_allowed), 1)
        self.assertTrue(r12_allowed[0].allowed)
        self.assertEqual(r12_allowed[0].lean_theorem, "rule12_sound_not_null")

        r14_blocked = scan_sql_text(
            self.conn, "SELECT (SELECT SUM(o.id + u.id) FROM orders o) FROM users u", rules="rule14"
        )
        self.assertEqual(len(r14_blocked), 1)
        self.assertFalse(r14_blocked[0].allowed)

        r14_allowed = scan_sql_text(
            self.conn, "SELECT (SELECT SUM(o.id + o.id) FROM orders o) FROM users u", rules="rule14"
        )
        self.assertEqual(len(r14_allowed), 1)
        self.assertTrue(r14_allowed[0].allowed)

    def test_malformed_statement_does_not_abort_subsequent_statements(self) -> None:
        unclosed_quote = scan_sql_text(
            self.conn,
            "SELECT 'unclosed; SELECT u.org_id FROM users u WHERE u.org_id = u.org_id;",
            rules="rule10",
        )
        self.assertEqual(len(unclosed_quote), 1)
        self.assertEqual(unclosed_quote[0].statement_index, 2)
        self.assertFalse(unclosed_quote[0].allowed)
        self.assertEqual(unclosed_quote[0].rule, "rule10")

        unmatched_paren = scan_sql_text(
            self.conn,
            "SELECT (1; SELECT u.org_id FROM users u WHERE u.org_id = u.org_id;",
            rules="rule10",
        )
        self.assertEqual(len(unmatched_paren), 2)
        self.assertEqual(unmatched_paren[0].statement_index, 1)
        self.assertFalse(unmatched_paren[0].allowed)
        self.assertEqual(unmatched_paren[1].statement_index, 2)
        self.assertFalse(unmatched_paren[1].allowed)
        self.assertEqual(unmatched_paren[1].rule, "rule10")


if __name__ == "__main__":
    unittest.main()
