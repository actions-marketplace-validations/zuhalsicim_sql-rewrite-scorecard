# Copyright 2026 Zuhal Karadavut
# SPDX-License-Identifier: Apache-2.0

"""Runnable quickstart verifying SQL queries against a DDL schema with Lean 4 3VL gates."""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

_SRC = str(Path(__file__).resolve().parents[1] / "src")
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)

from sql_rewrite_scorecard import (  # noqa: E402
    ScanReport,
    allow_not_in_to_not_exists,
    load_schema_connection,
    scan_sql_text,
)

SCHEMA_DDL = """
CREATE TABLE customers (
    id INT NOT NULL,
    email TEXT NOT NULL
);
CREATE TABLE orders (
    id INT NOT NULL,
    customer_id INT NOT NULL,
    coupon_code TEXT
);
CREATE TABLE blacklist (
    customer_id INT NOT NULL
);
"""

CANDIDATE_QUERIES = """
-- 1. Sound NOT IN: preserved NOT NULL column vs NOT NULL subquery column
SELECT c.id
FROM customers AS c
LEFT JOIN orders AS o ON c.id = o.customer_id
WHERE c.id NOT IN (SELECT customer_id FROM blacklist);

-- 2. Unsound NOT IN: orders.customer_id is NOT NULL in DDL, but LEFT JOIN null-extends unmatched rows
SELECT c.id, o.id
FROM customers AS c
LEFT JOIN orders AS o ON c.id = o.customer_id
WHERE o.customer_id NOT IN (SELECT customer_id FROM blacklist);

-- 3. Unsound COUNT(col): coupon_code is nullable, so COUNT(o.coupon_code) != COUNT(*)
SELECT COUNT(o.coupon_code) FROM orders AS o;

-- 4. Unsound outer-join WHERE filter on null-producing side
SELECT c.id FROM customers AS c LEFT JOIN orders AS o ON c.id = o.customer_id WHERE o.id = 42;

-- 5. Unsound literal NOT IN list containing NULL
SELECT c.id FROM customers AS c WHERE c.id NOT IN (10, NULL);
"""


def run_quickstart() -> int:
    with tempfile.TemporaryDirectory() as tmp_dir:
        schema_file = Path(tmp_dir) / "schema.sql"
        schema_file.write_text(SCHEMA_DDL.strip() + "\n", encoding="utf-8")

        conn = load_schema_connection(schema_file)
        try:
            direct_decision = allow_not_in_to_not_exists(
                conn,
                "customers",
                "id",
                "blacklist",
                "customer_id",
                query="SELECT id FROM customers WHERE id NOT IN (SELECT customer_id FROM blacklist)",
            )
            assert direct_decision.allowed, direct_decision.reason

            findings = scan_sql_text(conn, CANDIDATE_QUERIES, source="quickstart.sql")
        finally:
            conn.close()

    report = ScanReport(tuple(findings))
    print(report.summary)
    for item in report.findings:
        verdict = "ALLOW" if item.allowed else "BLOCK"
        print(f"  [{verdict}] {item.rule} ({item.lean_theorem}): {item.display_expression()} -> {item.reason}")

    assert report.checked_count == 5, f"Expected 5 checks, got {report.checked_count}"
    assert report.blocked_count == 4, f"Expected 4 blocked checks, got {report.blocked_count}"
    expected_theorems = [
        ("rule01", True, "rule01_sound_not_null"),
        ("rule01", False, "rule01_unsound_outer_null"),
        ("rule02", False, "rule02_unsound_nullable"),
        ("rule05", False, "rule05_unsound_outer_join"),
        ("rule07", False, "rule07_not_in_with_null_always_false"),
    ]
    actual_theorems = [(f.rule, f.allowed, f.lean_theorem) for f in report.findings]
    assert actual_theorems == expected_theorems, f"Unexpected findings: {actual_theorems}"
    return 0


if __name__ == "__main__":
    raise SystemExit(run_quickstart())
