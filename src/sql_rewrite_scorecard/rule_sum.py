# Copyright 2026 Zuhal Karadavut
# SPDX-License-Identifier: Apache-2.0

"""Rule 14: SUM(a + b) equivalence to SUM(a) + SUM(b)."""

from __future__ import annotations

import sqlite3

from sql_rewrite_scorecard.ast_visitors import parse_bare_column_ref
from sql_rewrite_scorecard.models import JoinNode, QueryFinding, Token
from sql_rewrite_scorecard.nullability import (
    inspect_column_nullability,
    is_nonnull_literal,
    is_shadowed_bool_column,
)
from sql_rewrite_scorecard.tokens import (
    find_matching_paren,
    format_tokens,
    is_punct,
    is_subquery_tokens,
    is_word,
    unwrap_parens,
)


def _is_binary_plus(tokens: list[Token], idx: int) -> bool:
    """Tell a + b apart from a leading sign (+a) and an exponent (1e+3)."""
    if tokens[idx] != ("OTHER", "+") or idx == 0 or tokens[idx - 1][0] == "OTHER":
        return False
    return not (is_word(tokens, idx - 1, "E") and idx > 1 and tokens[idx - 2][0] == "NUM")


def _addends(tokens: list[Token]) -> list[list[Token]]:
    """Split an expression on the additions outside parentheses and CASE ... END."""
    expr = unwrap_parens(tokens)
    parts: list[list[Token]] = []
    depth = start = 0
    for idx in range(len(expr)):
        if is_punct(expr, idx, "(") or is_word(expr, idx, "CASE"):
            depth += 1
        elif is_punct(expr, idx, ")") or is_word(expr, idx, "END"):
            depth -= 1
        elif depth == 0 and _is_binary_plus(expr, idx):
            parts.append(expr[start:idx])
            start = idx + 1
    if not parts:
        return [expr]
    parts.append(expr[start:])
    return [term for part in parts for term in _addends(part)]


def _judge(
    conn: sqlite3.Connection,
    terms: list[list[Token]],
    node: JoinNode,
    tables: dict[str, str],
    columns: dict[str, dict[str, str]],
) -> tuple[list[str], str | None]:
    """Return a label for each term and the first reason to block, if any."""
    labels: list[str] = []
    problem: str | None = None
    for term in terms:
        if is_nonnull_literal(term, node, tables, columns):
            labels.append(format_tokens(term))
            continue
        ref = is_shadowed_bool_column(term, node, tables, columns) or parse_bare_column_ref(term)
        if ref is None:
            label = format_tokens(term)
            why = f"the non-nullability of {label} cannot be verified against the schema"
        else:
            info = inspect_column_nullability(conn, ref, node, tables, columns)
            label = info.label
            why = None
            if info.error is not None:
                why = info.error.removeprefix("Blocked: ").rstrip(".")
            elif not info.is_not_null:
                why = f"{label} is nullable"
            elif info.is_null_extended:
                why = f"{label} can be null-extended by an outer join"
        labels.append(label)
        problem = problem or why
    return labels, problem


def _iter_sum_arg_slices(branch_tokens: list[Token]) -> list[list[Token]]:
    """Return argument token slices for top-level SUM(...) calls outside subqueries."""
    slices: list[list[Token]] = []
    pos = 0
    limit = len(branch_tokens)
    while pos < limit:
        if is_punct(branch_tokens, pos, "("):
            close = find_matching_paren(branch_tokens, pos)
            if is_subquery_tokens(branch_tokens[pos + 1 : close]):
                pos = close + 1
                continue
        if is_word(branch_tokens, pos, "SUM") and is_punct(branch_tokens, pos + 1, "("):
            close = find_matching_paren(branch_tokens, pos + 1)
            slices.append(branch_tokens[pos + 2 : close])
            pos = close + 1
            continue
        pos += 1
    return slices


def check_rule14_sum_of_addition(
    conn: sqlite3.Connection,
    branch_tokens: list[Token],
    node: JoinNode,
    tables: dict[str, str],
    columns: dict[str, dict[str, str]],
    *,
    source: str,
    stmt_index: int,
    line: int,
    stmt_sql: str,
) -> list[QueryFinding]:
    """Check Rule 14: SUM(a + b) equivalence to SUM(a) + SUM(b)."""
    findings: list[QueryFinding] = []
    for arg_tokens in _iter_sum_arg_slices(branch_tokens):
        if is_word(arg_tokens, 0, "DISTINCT"):
            continue
        if is_word(arg_tokens, 0, "ALL"):
            arg_tokens = arg_tokens[1:]
        terms = _addends(arg_tokens)
        if len(terms) < 2 or all(is_nonnull_literal(term, node, tables, columns) for term in terms):
            continue
        labels, problem = _judge(conn, terms, node, tables, columns)
        expr = " + ".join(labels)
        split = " + ".join(f"SUM({label})" for label in labels)
        if problem is None:
            reason = f"Allowed: every term of SUM({expr}) is NOT NULL; it equals {split}."
        else:
            reason = (
                f"Blocked: {problem}. SUM({expr}) skips a row when any term is NULL, "
                f"so it is not guaranteed to equal {split}."
            )
        findings.append(
            QueryFinding(
                source=source,
                statement_index=stmt_index,
                line=line,
                outer_column=expr,
                inner_column="",
                allowed=problem is None,
                reason=reason,
                query=stmt_sql,
                rule="rule14",
                lean_theorem="",
            )
        )
    return findings
