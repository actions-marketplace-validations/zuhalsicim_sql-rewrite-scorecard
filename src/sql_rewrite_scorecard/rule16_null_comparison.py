# Copyright 2026 Zuhal Karadavut
# SPDX-License-Identifier: Apache-2.0

"""Rule 16: flag comparisons against literal NULL (=, <>, !=, <, <=, >, >=)."""

from __future__ import annotations

from sql_rewrite_scorecard.models import QueryFinding, Token
from sql_rewrite_scorecard.tokens import (
    collect_atomic_predicates,
    format_tokens,
    is_null_literal,
    parse_simple_comparison,
    unwrap_parens,
)


def _suggestion_for(op: str) -> str:
    if op == "=":
        return "IS NULL"
    if op in ("<>", "!="):
        return "IS NOT NULL"
    return "IS NULL / IS NOT NULL (ordering comparisons with NULL always yield UNKNOWN)"


def check_rule16_null_comparison(
    clause_tokens: list[Token],
    *,
    source: str,
    stmt_index: int,
    line: int,
    stmt_sql: str,
) -> list[QueryFinding]:
    """Check Rule 16: comparisons with literal NULL always evaluate to UNKNOWN."""
    findings: list[QueryFinding] = []
    for atom in collect_atomic_predicates(clause_tokens):
        comp = parse_simple_comparison(atom)
        if comp is None:
            continue
        lhs, op, rhs = comp
        lhs_unwrapped = unwrap_parens(lhs)
        rhs_unwrapped = unwrap_parens(rhs)
        if not (is_null_literal(lhs_unwrapped) or is_null_literal(rhs_unwrapped)):
            continue
        lhs_label = "NULL" if is_null_literal(lhs_unwrapped) else format_tokens(lhs_unwrapped)
        rhs_label = "NULL" if is_null_literal(rhs_unwrapped) else format_tokens(rhs_unwrapped)
        suggestion = _suggestion_for(op)
        findings.append(
            QueryFinding(
                source=source,
                statement_index=stmt_index,
                line=line,
                outer_column=lhs_label,
                inner_column=rhs_label,
                allowed=False,
                reason=(
                    f"Blocked: {lhs_label} {op} {rhs_label} always evaluates to UNKNOWN "
                    f"and never matches a row; use {suggestion}."
                ),
                query=stmt_sql,
                rule="rule16",
                lean_theorem="",
                display_operator=op,
            )
        )
    return findings
