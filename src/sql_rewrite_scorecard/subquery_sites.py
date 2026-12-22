# Copyright 2026 Zuhal Karadavut
# SPDX-License-Identifier: Apache-2.0

"""Column-reference parsing, compound branch splitting, and NOT IN subquery site extraction."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from functools import partial

from sql_rewrite_scorecard.models import ColumnRef, JoinNode, NotInSite, QueryAnalysis, Token
from sql_rewrite_scorecard.tokens import (
    FROM_STOP_KEYWORDS,
    LHS_BOUNDARY_WORDS,
    LITERAL_KEYWORDS,
    NON_ALIAS_KEYWORDS,
    extract_clause_slices,
    find_matching_open_paren,
    find_matching_paren,
    is_punct,
    is_subquery_tokens,
    is_word,
    runs_before_grouping,
    unwrap_parens,
)

AnalyzeFn = Callable[[list[Token], dict[str, JoinNode] | None], QueryAnalysis]
ParseWithFn = Callable[
    [list[Token], dict[str, JoinNode] | None],
    tuple[dict[str, JoinNode], int, list[JoinNode], list[tuple[list[Token], dict[str, JoinNode]]]],
]


def _is_column_token(token: Token) -> bool:
    kind, val = token
    if kind == "IDENT":
        return True
    return kind == "WORD" and val.upper() not in LITERAL_KEYWORDS


def parse_bare_column_ref(tokens: list[Token]) -> ColumnRef | None:
    unwrapped = unwrap_parens(tokens)
    if len(unwrapped) == 1 and _is_column_token(unwrapped[0]):
        return None, unwrapped[0][1]
    if (
        len(unwrapped) == 3
        and unwrapped[0][0] in ("WORD", "IDENT")
        and is_punct(unwrapped, 1, ".")
        and _is_column_token(unwrapped[2])
    ):
        return unwrapped[0][1], unwrapped[2][1]
    if (
        len(unwrapped) == 5
        and unwrapped[0][0] in ("WORD", "IDENT")
        and is_punct(unwrapped, 1, ".")
        and unwrapped[2][0] in ("WORD", "IDENT")
        and is_punct(unwrapped, 3, ".")
        and _is_column_token(unwrapped[4])
    ):
        return unwrapped[2][1], unwrapped[4][1]
    return None


def _is_lhs_boundary(tokens: list[Token], idx: int) -> bool:
    if idx < 0:
        return True
    if is_punct(tokens, idx, "(") or is_punct(tokens, idx, ","):
        return True
    return is_word(tokens, idx, *LHS_BOUNDARY_WORDS)


def extract_lhs_column_ref(tokens: list[Token], not_pos: int) -> ColumnRef | None:
    end = not_pos - 1
    if end < 0:
        return None
    if is_punct(tokens, end, ")"):
        open_idx = find_matching_open_paren(tokens, end)
        if open_idx is None or not _is_lhs_boundary(tokens, open_idx - 1):
            return None
        return parse_bare_column_ref(tokens[open_idx + 1 : end])
    if not _is_column_token(tokens[end]):
        return None
    start = end
    if start >= 2 and is_punct(tokens, start - 1, ".") and tokens[start - 2][0] in ("WORD", "IDENT"):
        start -= 2
        if start >= 2 and is_punct(tokens, start - 1, ".") and tokens[start - 2][0] in ("WORD", "IDENT"):
            start -= 2
    if not _is_lhs_boundary(tokens, start - 1):
        return None
    return parse_bare_column_ref(tokens[start : end + 1])


def split_compound_branches(tokens: list[Token]) -> list[list[Token]]:
    branches: list[list[Token]] = []
    start = 0
    depth = 0
    pos = 0
    end = len(tokens)
    while pos < end:
        if is_punct(tokens, pos, "("):
            depth += 1
        elif is_punct(tokens, pos, ")"):
            depth = max(0, depth - 1)
        elif depth == 0 and is_word(tokens, pos, "UNION", "INTERSECT", "EXCEPT"):
            if pos > start:
                branches.append(tokens[start:pos])
            pos += 1
            if is_word(tokens, pos, "ALL"):
                pos += 1
            start = pos
            continue
        pos += 1
    if start < end:
        branches.append(tokens[start:end])
    return branches


def _names_grouping_sets(clause: list[Token]) -> bool:
    return any(
        (is_word(clause, idx, "ROLLUP", "CUBE") and is_punct(clause, idx + 1, "("))
        or (is_word(clause, idx, "GROUPING") and is_word(clause, idx + 1, "SETS"))
        or (is_word(clause, idx, "WITH") and is_word(clause, idx + 1, "ROLLUP", "CUBE"))
        for idx in range(len(clause))
    )


def has_total_row(tokens: list[Token]) -> bool:
    """Return True if a branch of the query groups by ROLLUP, CUBE or GROUPING SETS."""
    branches = split_compound_branches(unwrap_parens(tokens))
    if len(branches) > 1:
        return any(has_total_row(branch) for branch in branches)
    return any(
        _names_grouping_sets(clause)
        for branch in branches
        for clause in extract_clause_slices(branch, frozenset({"GROUP"}))
    )


def extract_select_target(branch: list[Token]) -> ColumnRef | None:
    unwrapped = unwrap_parens(branch)
    if not is_word(unwrapped, 0, "SELECT"):
        return None
    pos = 1
    if is_word(unwrapped, pos, "DISTINCT", "ALL"):
        pos += 1
    proj: list[Token] = []
    depth = 0
    while pos < len(unwrapped):
        tok = unwrapped[pos]
        if tok == ("PUNCT", "("):
            depth += 1
        elif tok == ("PUNCT", ")"):
            depth = max(0, depth - 1)
        elif depth == 0:
            if tok == ("PUNCT", ","):
                return None
            if tok == ("PUNCT", ";") or is_word(unwrapped, pos, "FROM", *FROM_STOP_KEYWORDS):
                break
        proj.append(tok)
        pos += 1
    if not proj:
        return None
    if len(proj) >= 3 and is_word(proj, len(proj) - 2, "AS") and proj[-1][0] in ("WORD", "IDENT"):
        proj = proj[:-2]
    elif (
        len(proj) >= 2
        and proj[-1][0] in ("WORD", "IDENT")
        and not is_punct(proj, len(proj) - 2, ".")
        and (proj[-1][0] == "IDENT" or proj[-1][1].upper() not in NON_ALIAS_KEYWORDS)
        and (proj[-2][0] in ("WORD", "IDENT", "STR", "NUM") or is_punct(proj, len(proj) - 2, ")"))
    ):
        proj = proj[:-1]
    return parse_bare_column_ref(proj)


def extract_subquery_branches_with(
    sub_tokens: list[Token],
    outer_ctes: dict[str, JoinNode],
    *,
    analyze_fn: AnalyzeFn,
    parse_with_fn: ParseWithFn,
) -> list[tuple[JoinNode, ColumnRef | None]]:
    unwrapped = unwrap_parens(sub_tokens)
    ctes, pos, _, _ = parse_with_fn(unwrapped, outer_ctes)
    branches = split_compound_branches(unwrapped[pos:])
    result: list[tuple[JoinNode, ColumnRef | None]] = []
    for branch in branches:
        branch_unwrapped = unwrap_parens(branch)
        if is_word(branch_unwrapped, 0, "WITH"):
            result.extend(
                extract_subquery_branches_with(
                    branch_unwrapped,
                    ctes,
                    analyze_fn=analyze_fn,
                    parse_with_fn=parse_with_fn,
                )
            )
            continue
        branch_analysis = analyze_fn(branch_unwrapped, ctes)
        target = extract_select_target(branch_unwrapped)
        node = branch_analysis.outer
        result.append((replace(node, total_row=node.total_row or has_total_row(branch_unwrapped)), target))
    return result


def collect_not_in_sites_with(
    tokens: list[Token],
    outer_ctes: dict[str, JoinNode] | None,
    *,
    analyze_fn: AnalyzeFn,
    parse_with_fn: ParseWithFn,
    enclosing: tuple[JoinNode, ...] = (),
) -> list[NotInSite]:
    collect = partial(collect_not_in_sites_with, analyze_fn=analyze_fn, parse_with_fn=parse_with_fn)
    unwrapped = unwrap_parens(tokens)
    ctes, pos, _, cte_bodies = parse_with_fn(unwrapped, outer_ctes)
    sites: list[NotInSite] = []
    for body_tokens, body_ctes in cte_bodies:
        sites.extend(collect(body_tokens, body_ctes, enclosing=enclosing))

    for branch in split_compound_branches(unwrapped[pos:]):
        branch_unwrapped = unwrap_parens(branch)
        if is_word(branch_unwrapped, 0, "WITH"):
            sites.extend(collect(branch_unwrapped, ctes, enclosing=enclosing))
            continue
        before_grouping = analyze_fn(branch_unwrapped, ctes).outer
        after_grouping = replace(
            before_grouping, total_row=before_grouping.total_row or has_total_row(branch_unwrapped)
        )
        idx = 0
        end = len(branch_unwrapped)
        while idx < end:
            node = before_grouping if runs_before_grouping(branch_unwrapped, idx) else after_grouping
            if (
                idx + 2 < end
                and is_word(branch_unwrapped, idx, "NOT")
                and is_word(branch_unwrapped, idx + 1, "IN")
                and is_punct(branch_unwrapped, idx + 2, "(")
            ):
                close_idx = find_matching_paren(branch_unwrapped, idx + 2)
                sub_tokens = branch_unwrapped[idx + 3 : close_idx]
                if is_subquery_tokens(sub_tokens):
                    lhs_ref = extract_lhs_column_ref(branch_unwrapped, idx)
                    inner_branches = extract_subquery_branches_with(
                        sub_tokens,
                        ctes,
                        analyze_fn=analyze_fn,
                        parse_with_fn=parse_with_fn,
                    )
                    sites.append(
                        NotInSite(
                            outer_node=node,
                            lhs_ref=lhs_ref,
                            inner_branches=tuple(inner_branches),
                            enclosing=enclosing,
                        )
                    )
                    sites.extend(collect(sub_tokens, ctes, enclosing=(node, *enclosing)))
                    idx = close_idx + 1
                    continue
            if is_punct(branch_unwrapped, idx, "("):
                close_idx = find_matching_paren(branch_unwrapped, idx)
                inner_tokens = branch_unwrapped[idx + 1 : close_idx]
                if is_subquery_tokens(inner_tokens):
                    sites.extend(collect(inner_tokens, ctes, enclosing=(node, *enclosing)))
                    idx = close_idx + 1
                    continue
            idx += 1
    return sites


def format_ref(ref: ColumnRef | None) -> str:
    if ref is None:
        return "<expression>"
    qual, col = ref
    return f"{qual}.{col}" if qual is not None else col


def has_not_in_tokens(tokens: list[Token]) -> bool:
    for idx in range(len(tokens) - 2):
        if is_word(tokens, idx, "NOT") and is_word(tokens, idx + 1, "IN") and is_punct(tokens, idx + 2, "("):
            return True
    return False
