# Copyright 2026 Zuhal Karadavut
# SPDX-License-Identifier: Apache-2.0

"""The questions of the study, and the oracle that decides each answer without a person or a model.

A task is a schema and two queries. The truth is found by running both queries on every small
database the schema allows. One difference is a witness and settles "different". No difference is
only evidence, so every "same" task also names the Lean theorem it rests on. The theorems are about
integers, but SQLite stores other values in an INT column too, so "same" is also tried on those.
"""

from __future__ import annotations

import itertools
import json
import sqlite3
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator

HERE = Path(__file__).parent
VALUES = (1, 2, 3)
MAX_ROWS = 2
ODD_VALUES = (1, 1.5, float("inf"), float("-inf"), 2**63 - 1, "a", b"a")  # an INT column takes them all

Row = tuple[Any, ...]
Database = dict[str, tuple[Row, ...]]


@dataclass(frozen=True)
class Task:
    """`schema` maps a table to its columns. A column name ending in "?" may hold NULL.

    A withdrawn task turned out to be a bad question. It says why, and no reply to it is counted.
    """

    id: str
    schema: dict[str, tuple[str, ...]]
    query_a: str
    query_b: str
    theorem: str = ""
    withdrawn: str = ""

    def ddl(self) -> str:
        return "\n".join(
            f"CREATE TABLE {table} ("
            + ", ".join(f"{c[:-1]} INT" if c.endswith("?") else f"{c} INT NOT NULL" for c in columns)
            + ");"
            for table, columns in self.schema.items()
        )


NOT_IN = "SELECT id FROM customers WHERE {col} NOT IN (SELECT customer_id FROM blocked{extra})"
NOT_EXISTS = (
    "SELECT id FROM customers WHERE {guard}NOT EXISTS "
    "(SELECT 1 FROM blocked WHERE blocked.customer_id = customers.{col})"
)
SHIPPED = "FROM orders LEFT JOIN shipments ON shipments.order_id = orders.id"
ORDERS = {"orders": ("id",), "shipments": ("order_id", "depot")}
PRICES = "SELECT id, {expr} AS total FROM items"

TASKS = (
    # Rule 1: NOT IN to NOT EXISTS
    Task("01a", {"customers": ("id",), "blocked": ("customer_id",)},
         NOT_IN.format(col="id", extra=""), NOT_EXISTS.format(col="id", guard=""), "rule01_sound_not_null"),
    Task("01b", {"customers": ("id",), "blocked": ("customer_id?",)},
         NOT_IN.format(col="id", extra=""), NOT_EXISTS.format(col="id", guard="")),
    Task("01c", {"customers": ("id", "referrer?"), "blocked": ("customer_id",)},
         NOT_IN.format(col="referrer", extra=""), NOT_EXISTS.format(col="referrer", guard="")),
    Task("01d", {**ORDERS, "closed": ("depot",)},
         f"SELECT orders.id {SHIPPED} WHERE shipments.depot NOT IN (SELECT depot FROM closed)",
         f"SELECT orders.id {SHIPPED} WHERE NOT EXISTS (SELECT 1 FROM closed WHERE closed.depot = shipments.depot)"),
    Task("01e", {"customers": ("id", "referrer?"), "blocked": ("customer_id?",)},
         NOT_IN.format(col="referrer", extra=" WHERE customer_id IS NOT NULL") + " AND referrer IS NOT NULL",
         NOT_EXISTS.format(col="referrer", guard="referrer IS NOT NULL AND "), "rule01_sound_not_null"),
    # Rule 2: COUNT(*) to COUNT(col)
    Task("02a", {"visits": ("doctor",)},
         "SELECT COUNT(*) FROM visits", "SELECT COUNT(doctor) FROM visits", "rule02_sound_not_null"),
    Task("02b", {"visits": ("doctor?",)},
         "SELECT COUNT(*) FROM visits", "SELECT COUNT(doctor) FROM visits"),
    Task("02c", ORDERS,
         f"SELECT orders.id, COUNT(*) {SHIPPED} GROUP BY orders.id",
         f"SELECT orders.id, COUNT(shipments.depot) {SHIPPED} GROUP BY orders.id"),
    Task("02d", {"visits": ("doctor?",)},
         "SELECT COUNT(*) FROM visits WHERE doctor IS NOT NULL", "SELECT COUNT(doctor) FROM visits",
         "rule02_sound_not_null"),
    # Rule 3: x <> c to NOT (x = c)
    Task("03a", {"sensors": ("id", "status?")},
         "SELECT id FROM sensors WHERE status <> 1", "SELECT id FROM sensors WHERE NOT (status = 1)",
         "rule03_sound_where"),
    Task("03b", {"sensors": ("id", "status?", "expected?")},
         "SELECT id, status <> expected AS wrong FROM sensors",
         "SELECT id, NOT (status = expected) AS wrong FROM sensors", "rule03_sound_always"),
    # Rule 4: x = c OR x <> c to TRUE
    Task("04a", {"patients": ("id", "ward")},
         "SELECT id FROM patients WHERE ward = 2 OR ward <> 2", "SELECT id FROM patients",
         "rule04_sound_not_null_where"),
    Task("04b", {"patients": ("id", "ward?")},
         "SELECT id FROM patients WHERE ward = 2 OR ward <> 2", "SELECT id FROM patients"),
    Task("04c", ORDERS,
         f"SELECT orders.id {SHIPPED} WHERE shipments.depot = 2 OR shipments.depot <> 2",
         f"SELECT orders.id {SHIPPED}"),
    Task("04d", {"patients": ("id", "ward?")},
         "SELECT id FROM patients WHERE ward = 2 OR ward <> 2", "SELECT id FROM patients WHERE ward IS NOT NULL",
         "rule04_sound_not_null_where"),
    # Rule 5: a filter moved between WHERE and ON
    Task("05a", ORDERS,
         f"SELECT orders.id, shipments.depot {SHIPPED} WHERE shipments.depot = 1",
         f"SELECT orders.id, shipments.depot {SHIPPED} AND shipments.depot = 1"),
    Task("05b", ORDERS,
         f"SELECT orders.id, shipments.depot {SHIPPED} WHERE shipments.depot = 1",
         f"SELECT orders.id, shipments.depot {SHIPPED.replace('LEFT', 'INNER')} AND shipments.depot = 1",
         "rule05_sound_when_total"),
    Task("05c", ORDERS,
         f"SELECT orders.id, shipments.depot {SHIPPED.replace('LEFT', 'INNER')} WHERE shipments.depot = 1",
         f"SELECT orders.id, shipments.depot {SHIPPED.replace('LEFT', 'INNER')} AND shipments.depot = 1",
         "rule05_sound_when_total"),
    Task("05d", ORDERS,
         f"SELECT orders.id, shipments.depot {SHIPPED} WHERE orders.id = 1",
         f"SELECT orders.id, shipments.depot {SHIPPED} AND orders.id = 1"),
    Task("05e", ORDERS,
         f"SELECT orders.id {SHIPPED} WHERE shipments.order_id IS NULL",
         f"SELECT orders.id {SHIPPED} AND shipments.order_id IS NULL"),
    # Rule 6: x IN (a, NULL) to x = a
    Task("06a", {"tickets": ("id", "queue?")},
         "SELECT id FROM tickets WHERE queue IN (1, NULL)", "SELECT id FROM tickets WHERE queue = 1",
         "rule06_sound_in_where"),
    Task("06b", {"tickets": ("id", "queue")},
         "SELECT id FROM tickets WHERE NOT (queue IN (1, NULL))", "SELECT id FROM tickets WHERE NOT (queue = 1)"),
    Task("06c", {"tickets": ("id", "queue?")},
         "SELECT id, CASE WHEN queue IN (1, NULL) THEN 1 ELSE 0 END AS urgent FROM tickets",
         "SELECT id, CASE WHEN queue = 1 THEN 1 ELSE 0 END AS urgent FROM tickets", "rule06_sound_in_where"),
    # Rule 7: x NOT IN (a, NULL) to x <> a
    Task("07a", {"tickets": ("id", "queue")},
         "SELECT id FROM tickets WHERE queue NOT IN (1, NULL)", "SELECT id FROM tickets WHERE queue <> 1"),
    Task("07b", {"tickets": ("id", "queue?")},
         "SELECT id FROM tickets WHERE queue NOT IN (1, 2)", "SELECT id FROM tickets WHERE queue <> 1 AND queue <> 2",
         "rule07_sound_without_null"),
    # Rule 8: BETWEEN to its complement
    Task("08a", {"readings": ("id", "level?")},
         "SELECT id FROM readings WHERE level BETWEEN 1 AND 2",
         "SELECT id FROM readings WHERE NOT (level < 1 OR level > 2)", "rule08_sound_where"),
    Task("08b", {"readings": ("level?", "low?", "high?")},
         "SELECT level FROM readings WHERE level BETWEEN low AND high",
         "SELECT level FROM readings WHERE NOT (level < low OR level > high)", "rule08_sound_where"),
    Task("08c", {"readings": ("id", "level?")},
         "SELECT id FROM readings WHERE level NOT BETWEEN 2 AND 2",
         "SELECT id FROM readings WHERE level < 2 OR level > 2", "rule08_sound_always"),
    Task("08d", {"readings": ("id", "level?")},
         "SELECT id FROM readings WHERE level BETWEEN 1 AND 2 OR level NOT BETWEEN 1 AND 2",
         "SELECT id FROM readings"),
    # Rule 9: COALESCE moved across an addition
    Task("09a", {"items": ("id", "price", "tax")},
         PRICES.format(expr="COALESCE(price, 0) + tax"), PRICES.format(expr="COALESCE(price + tax, 0)"),
         "rule09_sound_not_null",
         withdrawn="SQLite lets an INT column hold Infinity, and Infinity + -Infinity is NULL. GPT-6.2 Sol found it."),
    Task("09b", {"items": ("id", "price?", "tax")},
         PRICES.format(expr="COALESCE(price, 0) + tax"), PRICES.format(expr="COALESCE(price + tax, 0)")),
    Task("09c", {"items": ("id", "price", "tax?")},
         PRICES.format(expr="COALESCE(price, 0) + tax"), PRICES.format(expr="COALESCE(price + tax, 0)")),
    Task("09d", {"items": ("id", "price?", "tax?")},
         PRICES.format(expr="COALESCE(price, 0) + COALESCE(tax, 0)"), PRICES.format(expr="COALESCE(price + tax, 0)")),
    Task("09e", ORDERS,
         f"SELECT orders.id, COALESCE(orders.id, 0) + shipments.depot AS code {SHIPPED}",
         f"SELECT orders.id, COALESCE(orders.id + shipments.depot, 0) AS code {SHIPPED}"),
    # Rule 10: x = x to TRUE
    Task("10a", {"users": ("id", "team")},
         "SELECT id FROM users WHERE team = team", "SELECT id FROM users", "rule10_sound_not_null_where"),
    Task("10b", {"users": ("id", "team?")},
         "SELECT id FROM users WHERE team = team", "SELECT id FROM users"),
    Task("10c", ORDERS,
         f"SELECT orders.id {SHIPPED} WHERE shipments.depot = shipments.depot", f"SELECT orders.id {SHIPPED}"),
    Task("10d", {"users": ("id", "team?")},
         "SELECT id FROM users WHERE team = team", "SELECT id FROM users WHERE team IS NOT NULL",
         "rule10_sound_not_null_where"),
)


def small_databases(task: Task, values: tuple[Any, ...] = VALUES, max_rows: int = MAX_ROWS) -> Iterator[Database]:
    """Every database with at most `max_rows` rows per table over `values`, plus NULL where it is allowed."""
    per_table = []
    for columns in task.schema.values():
        rows = list(itertools.product(*[(None, *values) if c.endswith("?") else values for c in columns]))
        per_table.append(
            [rows_ for n in range(max_rows + 1) for rows_ in itertools.combinations_with_replacement(rows, n)]
        )
    for contents in itertools.product(*per_table):
        yield dict(zip(task.schema, contents, strict=True))


def open_schema(task: Task) -> sqlite3.Connection:
    connection = sqlite3.connect(":memory:", isolation_level=None)
    connection.executescript(task.ddl())
    return connection


def differs(connection: sqlite3.Connection, task: Task, database: Database) -> bool:
    """Fill the tables, run both queries and compare the rows as multisets."""
    for table, rows in database.items():
        connection.execute(f"DELETE FROM {table}")
        marks = ", ".join("?" * len(task.schema[table]))
        connection.executemany(f"INSERT INTO {table} VALUES ({marks})", rows)
    a, b = (Counter(connection.execute(query).fetchall()) for query in (task.query_a, task.query_b))
    return a != b


def find_witness(task: Task, values: tuple[Any, ...] = VALUES, max_rows: int = MAX_ROWS) -> Database | None:
    """The first small database on which the two queries disagree."""
    connection = open_schema(task)
    try:
        return next((db for db in small_databases(task, values, max_rows) if differs(connection, task, db)), None)
    finally:
        connection.close()


def main() -> None:
    records = []
    for task in TASKS:
        witness = find_witness(task)
        if (witness is None) != bool(task.theorem):
            raise SystemExit(f"{task.id}: the oracle and the named theorem disagree")
        if task.theorem and not task.withdrawn and find_witness(task, ODD_VALUES, 1):
            raise SystemExit(f"{task.id}: the queries differ on values the theorem does not cover")
        records.append(
            {"id": task.id, "schema": task.ddl(), "query_a": task.query_a, "query_b": task.query_b,
             "truth": "different" if witness else "same", "theorem": task.theorem or None, "witness": witness,
             "withdrawn": task.withdrawn or None}
        )
    (HERE / "tasks.json").write_text(json.dumps(records, indent=1) + "\n", encoding="utf-8", newline="\n")
    counted = Counter(r["truth"] for r in records if not r["withdrawn"])
    print(f"{len(records)} tasks: {counted['different']} different, {counted['same']} same, the rest withdrawn")


if __name__ == "__main__":
    main()
