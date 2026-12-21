# Copyright 2026 Zuhal Karadavut
# SPDX-License-Identifier: Apache-2.0

"""Backwards-compatible root entrypoint and re-export shim for sql_rewrite_scorecard."""

from __future__ import annotations

import sys
from pathlib import Path

_SRC = str(Path(__file__).resolve().parent / "src")
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)

from sql_rewrite_scorecard import (  # noqa: E402
    SUPPORTED_RULES,
    GateDecision,
    QueryFinding,
    ScanReport,
    allow_not_in_to_not_exists,
    load_schema_connection,
    main,
    parse_rules,
    scan_sql_path,
    scan_sql_text,
)

__all__ = (
    "SUPPORTED_RULES", "GateDecision", "QueryFinding", "ScanReport", "allow_not_in_to_not_exists",
    "load_schema_connection", "main", "parse_rules", "scan_sql_path", "scan_sql_text",
)

if __name__ == "__main__":
    raise SystemExit(main())
