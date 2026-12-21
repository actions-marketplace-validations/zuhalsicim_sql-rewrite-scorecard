# Copyright 2026 Zuhal Karadavut
# SPDX-License-Identifier: Apache-2.0

"""Backwards-compatible root entrypoint and re-export shim for optimizer_audit."""

from __future__ import annotations

import sys
from pathlib import Path

_SRC = str(Path(__file__).resolve().parent / "src")
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)

from sql_rewrite_scorecard.optimizer_audit import (  # noqa: E402
    audit_boundary_cases,
    audit_ten_rules,
    build_duckdb_db,
    build_sqlite_db,
    compare_engines,
    main,
    make_schemas,
    rows_meet,
    run_sql_duckdb,
    run_sql_sqlite,
    run_sqlglot_suite,
    sort_rows,
)

__all__ = (
    "audit_boundary_cases", "audit_ten_rules", "build_duckdb_db", "build_sqlite_db",
    "compare_engines", "main", "make_schemas", "rows_meet", "run_sql_duckdb",
    "run_sql_sqlite", "run_sqlglot_suite", "sort_rows",
)

if __name__ == "__main__":
    raise SystemExit(main())
