# Copyright 2026 Zuhal Karadavut
# SPDX-License-Identifier: Apache-2.0

"""SARIF 2.1.0 output for blocked SQL rewrites."""

import json
from pathlib import Path
from urllib.parse import quote

from sql_rewrite_scorecard.models import ScanReport


def _artifact_uri(source: str) -> str:
    if source == "<inline>":
        return "inline.sql"
    path = Path(source)
    return path.as_uri() if path.is_absolute() else quote(path.as_posix())


def format_sarif(report: ScanReport) -> str:
    results = []
    for item in report.findings:
        if item.allowed:
            continue
        location = {
            "artifactLocation": {"uri": _artifact_uri(item.source)},
            "region": {"startLine": item.line},
        }
        results.append(
            {
                "ruleId": item.rule,
                "level": "error",
                "message": {"text": f"{item.display_expression()}: {item.reason}"},
                "locations": [{"physicalLocation": location}],
            }
        )
    run = {"tool": {"driver": {"name": "sql-rewrite-gate"}}, "results": results}
    return json.dumps({"version": "2.1.0", "runs": [run]}, indent=2)
