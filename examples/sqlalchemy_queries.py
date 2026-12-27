# Copyright 2026 Zuhal Karadavut
# SPDX-License-Identifier: Apache-2.0

"""Run sample SQLAlchemy-style queries through scan_sql_text.

Uses SQLAlchemy Core compilation when installed, and falls back to the
equivalent SQL strings so the example runs with zero extra packages.
"""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from sql_rewrite_scorecard.gate import scan_sql_text  # noqa: E402

SCHEMA_DDL = """
CREATE TABLE customers (
    id INTEGER PRIMARY KEY NOT NULL,
    name TEXT NOT NULL
);

CREATE TABLE orders (
    id INTEGER PRIMARY KEY NOT NULL,
    customer_id INTEGER,
    coupon_code TEXT
);
"""

FALLBACK_QUERIES: list[tuple[str, str]] = [
    (
        "safe_count_star",
        "SELECT COUNT(*) FROM orders;",
    ),
    (
        "blocked_not_in",
        "SELECT id FROM customers WHERE id NOT IN (SELECT customer_id FROM orders);",
    ),
    (
        "blocked_count_nullable",
        "SELECT COUNT(coupon_code) FROM orders;",
    ),
    (
        "blocked_left_outer_join_where",
        "SELECT c.id FROM customers c LEFT OUTER JOIN orders o ON o.customer_id = c.id WHERE o.coupon_code = 'SAVE10';",
    ),
]


def compile_queries() -> list[tuple[str, str]]:
    """Compile sample queries with SQLAlchemy if available, else use fallback SQL."""
    try:
        from sqlalchemy import Column, Integer, MetaData, String, Table, func, select
        from sqlalchemy.dialects import sqlite
    except ImportError:
        return FALLBACK_QUERIES

    metadata = MetaData()
    customers = Table(
        "customers",
        metadata,
        Column("id", Integer, primary_key=True, nullable=False),
        Column("name", String, nullable=False),
    )
    orders = Table(
        "orders",
        metadata,
        Column("id", Integer, primary_key=True, nullable=False),
        Column("customer_id", Integer, nullable=True),
        Column("coupon_code", String, nullable=True),
    )
    dialect = sqlite.dialect()

    def render(stmt: object) -> str:
        return str(stmt.compile(dialect=dialect, compile_kwargs={"literal_binds": True})) + ";"  # type: ignore[attr-defined]

    return [
        ("safe_count_star", render(select(func.count()).select_from(orders))),
        ("blocked_not_in", render(select(customers.c.id).where(customers.c.id.notin_(select(orders.c.customer_id))))),
        ("blocked_count_nullable", render(select(func.count(orders.c.coupon_code)))),
        (
            "blocked_left_outer_join_where",
            render(
                select(customers.c.id)
                .select_from(customers.outerjoin(orders, orders.c.customer_id == customers.c.id))
                .where(orders.c.coupon_code == "SAVE10")
            ),
        ),
    ]


def main() -> int:
    conn = sqlite3.connect(":memory:")
    try:
        conn.executescript(SCHEMA_DDL)
        for label, sql in compile_queries():
            findings = scan_sql_text(conn, sql, source=f"sqlalchemy:{label}")
            status = "BLOCKED" if any(not f.allowed for f in findings) else "ALLOWED"
            rules = ", ".join(f.rule for f in findings) or "none"
            print(f"[{status}] {label} (rules: {rules})")
            print(f"  SQL: {sql}")
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
