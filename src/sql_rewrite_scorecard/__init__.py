# Copyright 2026 Zuhal Karadavut
# SPDX-License-Identifier: Apache-2.0

"""Lean 4-verified SQL three-valued logic schema gate and empirical optimizer audit."""

from __future__ import annotations

from sql_rewrite_scorecard.cli import main
from sql_rewrite_scorecard.gate import scan_sql_path, scan_sql_text
from sql_rewrite_scorecard.models import (
    SUPPORTED_RULES,
    GateDecision,
    QueryFinding,
    ScanReport,
    parse_rules,
)
from sql_rewrite_scorecard.nullability import load_schema_connection
from sql_rewrite_scorecard.rewrite_rules import allow_not_in_to_not_exists

__all__ = [
    "SUPPORTED_RULES",
    "GateDecision",
    "QueryFinding",
    "ScanReport",
    "allow_not_in_to_not_exists",
    "load_schema_connection",
    "main",
    "parse_rules",
    "scan_sql_path",
    "scan_sql_text",
]
