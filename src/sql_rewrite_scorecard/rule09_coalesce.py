# Copyright 2026 Zuhal Karadavut
# SPDX-License-Identifier: Apache-2.0
"""Rule 9: COALESCE(x, 0) + y equivalence to COALESCE(x + y, 0)."""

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
    is_null_literal,
    is_punct,
    is_subquery_tokens,
    is_word,
    split_top_level_commas,
    unwrap_parens,
)

_RHS_STOP_WORDS = frozenset(
    {
        "AS",
        "FROM",
        "WHERE",
        "GROUP",
        "HAVING",
        "ORDER",
        "LIMIT",
        "OFFSET",
        "UNION",
        "INTERSECT",
        "EXCEPT",
        "AND",
        "OR",
        "THEN",
        "ELSE",
        "END",
        "WHEN",
        "ON",
        "USING",
        "JOIN",
        "INNER",
        "LEFT",
        "RIGHT",
        "FULL",
        "CROSS",
    }
)
_RHS_STOP_PUNCTS = frozenset({",", ")", ";", "=", "<>", "!=", "<", "<=", ">", ">="})


def _extract_rhs_operand(tokens: list[Token], start: int) -> tuple[list[Token], int]:
    """Slice the right-hand operand after '+' until a clause or expression boundary."""
    idx = start
    end = len(tokens)
    depth = 0
    while idx < end:
        kind, val = tokens[idx]
        if kind == "PUNCT" and val == "(":
            depth += 1
        elif kind == "PUNCT" and val == ")":
            if depth == 0:
                break
            depth -= 1
        elif depth == 0:
            if kind in ("PUNCT", "OTHER", "OP") and val in _RHS_STOP_PUNCTS:
                break
            if kind == "WORD" and val.upper() in _RHS_STOP_WORDS:
                break
        idx += 1
    return tokens[start:idx], idx


def _check_operand(
    conn: sqlite3.Connection,
    expr_tokens: list[Token],
    node: JoinNode,
    tables: dict[str, str],
    columns: dict[str, dict[str, str]],
    *,
    role: str,
) -> tuple[bool, str, str, str]:
    """Return (is_safe, label, theorem_if_blocked, reason_if_blocked)."""
    unwrapped = unwrap_parens(expr_tokens)
    theorem = "rule09_unsound_nullable" if role == "first" else "rule09_unsound_second_null"
    if not unwrapped:
        return False, "", theorem, "Blocked: missing operand in COALESCE(x, 0) + y."
    if is_null_literal(unwrapped):
        return (
            False,
            "NULL",
            theorem,
            f"Blocked: {role} operand is literal NULL; COALESCE(x, 0) + y diverges from COALESCE(x + y, 0).",
        )
    if is_nonnull_literal(unwrapped, node, tables, columns):
        return True, format_tokens(unwrapped), "", ""
    col_ref = is_shadowed_bool_column(unwrapped, node, tables, columns) or parse_bare_column_ref(unwrapped)
    if col_ref is None:
        label = format_tokens(unwrapped)
        return (
            False,
            label,
            theorem,
            (
                f"Blocked: {label} is an expression whose non-nullability cannot be verified "
                "against the schema; COALESCE(x, 0) + y may diverge from COALESCE(x + y, 0)."
            ),
        )
    info = inspect_column_nullability(conn, col_ref, node, tables, columns)
    if info.error is not None:
        return False, info.label, theorem, info.error
    if not info.is_not_null:
        return (
            False,
            info.label,
            theorem,
            f"Blocked: {info.label} is nullable; COALESCE(x, 0) + y diverges from COALESCE(x + y, 0) when NULL.",
        )
    if info.is_null_extended:
        return (
            False,
            info.label,
            theorem,
            (
                f"Blocked: {info.label} can be null-extended by an outer join; "
                "COALESCE(x, 0) + y diverges from COALESCE(x + y, 0) on unmatched rows."
            ),
        )
    return True, info.label, "", ""


def check_rule09_coalesce_add(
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
    """Check Rule 9: COALESCE(x, 0) + y equivalence to COALESCE(x + y, 0)."""
    findings: list[QueryFinding] = []
    pos, total = 0, len(branch_tokens)
    while pos < total:
        if is_punct(branch_tokens, pos, "("):
            close_pos = find_matching_paren(branch_tokens, pos)
            if is_subquery_tokens(branch_tokens[pos + 1 : close_pos]):
                pos = close_pos + 1
                continue
        if not (pos + 1 < total and is_word(branch_tokens, pos, "COALESCE") and is_punct(branch_tokens, pos + 1, "(")):
            pos += 1
            continue
        idx, end = pos, total
        close_idx = find_matching_paren(branch_tokens, idx + 1)
        args = split_top_level_commas(branch_tokens[idx + 2 : close_idx])
        plus_idx = close_idx + 1
        if len(args) == 2 and plus_idx < end and branch_tokens[plus_idx][1] == "+":
            fallback = unwrap_parens(args[1])
            if len(fallback) == 1 and fallback[0][1] == "0":
                rhs_tokens, next_idx = _extract_rhs_operand(branch_tokens, plus_idx + 1)
                if rhs_tokens:
                    x_ok, x_label, x_theorem, x_reason = _check_operand(
                        conn, args[0], node, tables, columns, role="first"
                    )
                    y_ok, y_label, y_theorem, y_reason = _check_operand(
                        conn, rhs_tokens, node, tables, columns, role="second"
                    )
                    if not x_ok:
                        allowed, theorem, reason = False, x_theorem, x_reason
                    elif not y_ok:
                        allowed, theorem, reason = False, y_theorem, y_reason
                    else:
                        allowed, theorem = True, "rule09_sound_not_null"
                        reason = (
                            f"Allowed: both {x_label} and {y_label} are NOT NULL and not "
                            "null-extended by an outer join; COALESCE(x, 0) + y equals COALESCE(x + y, 0)."
                        )
                    findings.append(
                        QueryFinding(
                            source=source,
                            statement_index=stmt_index,
                            line=line,
                            outer_column=x_label,
                            inner_column=y_label,
                            allowed=allowed,
                            reason=reason,
                            query=stmt_sql,
                            rule="rule09",
                            lean_theorem=theorem,
                        )
                    )
                    pos = next_idx
                    continue
        pos = close_idx + 1
    return findings
