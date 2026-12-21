# Copyright 2026 Zuhal Karadavut
# SPDX-License-Identifier: Apache-2.0

"""Shared test helpers for SQL 3VL schema gate and CLI unit tests."""

from __future__ import annotations

import contextlib
import io
import os
import sqlite3
import sys
from pathlib import Path
from unittest import mock

_SRC = str(Path(__file__).resolve().parents[1] / "src")
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)

from sql_rewrite_scorecard.cli import main  # noqa: E402

NOT_IN = "SELECT x FROM l WHERE x NOT IN (SELECT y FROM r) ORDER BY x"
NOT_EXISTS = "SELECT x FROM l WHERE NOT EXISTS (SELECT 1 FROM r WHERE r.y = l.x) ORDER BY x"


def load_db(ddl: list[str]) -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    for stmt in ddl:
        conn.execute(stmt)
    return conn


def fetch_rows(conn: sqlite3.Connection, query: str) -> list[tuple[object, ...]]:
    return conn.execute(query).fetchall()


def multi_rule_schema_conn() -> sqlite3.Connection:
    return load_db(
        [
            "CREATE TABLE s (id INT NOT NULL, label TEXT NOT NULL);",
            "CREATE TABLE m (id INT NOT NULL, x INT NOT NULL, note TEXT);",
            "CREATE TABLE r (y INT NOT NULL, opt INT);",
            "CREATE TABLE nullable_t (x INT, c INT);",
        ]
    )


def run_cli(
    argv: list[str],
    *,
    env: dict[str, str] | None = None,
) -> tuple[int, str, str]:
    stdout = io.StringIO()
    stderr = io.StringIO()
    patch_env = env if env is not None else {}
    with (
        mock.patch.dict(os.environ, patch_env, clear=False),
        contextlib.redirect_stdout(stdout),
        contextlib.redirect_stderr(stderr),
    ):
        code = main(argv)
    return code, stdout.getvalue(), stderr.getvalue()
