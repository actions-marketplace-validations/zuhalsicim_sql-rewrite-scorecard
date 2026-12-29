# Copyright 2026 Zuhal Karadavut
# SPDX-License-Identifier: Apache-2.0

"""CLI report formats and blocking behavior."""

import json
import tempfile
import unittest
from importlib.metadata import PackageNotFoundError
from pathlib import Path
from unittest import mock

from sql_rewrite_scorecard.models import SUPPORTED_RULES
from sql_rewrite_scorecard.sarif import SARIF_SCHEMA, TOOL_INFO_URI, _tool_version
from tests._helpers import run_cli


class TestSarif(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        schema = Path(tmp.name) / "schema.sql"
        schema.write_text("CREATE TABLE t (x INT, y INT NOT NULL);", encoding="utf-8")
        self.args = ["--schema", str(schema), "--rules", "rule02"]
        self.blocked = ["--query", "SELECT COUNT(x) FROM t"]

    def test_mixed_file(self) -> None:
        path = Path(self.args[1]).with_name("two #queries.sql")
        path.write_text("SELECT COUNT(y) FROM t;\nSELECT COUNT(x) FROM t;", encoding="utf-8")
        code, out, err = run_cli([*self.args, "--sql-file", str(path), "--format", "sarif"])
        self.assertEqual((code, err), (1, ""))
        log = json.loads(out)
        self.assertEqual(log["$schema"], SARIF_SCHEMA)
        self.assertEqual(log["version"], "2.1.0")
        (run,) = log["runs"]
        driver = run["tool"]["driver"]
        self.assertEqual(driver["name"], "sql-rewrite-gate")
        self.assertEqual(driver["informationUri"], TOOL_INFO_URI)
        self.assertTrue(driver["version"])
        rules_by_id = {rule["id"]: rule for rule in driver["rules"]}
        self.assertEqual(set(rules_by_id), set(SUPPORTED_RULES))
        self.assertTrue(rules_by_id["rule02"]["shortDescription"]["text"])
        (result,) = run["results"]
        self.assertEqual(result["ruleId"], "rule02")
        self.assertIn("COUNT", result["message"]["text"])
        loc = result["locations"][0]["physicalLocation"]
        self.assertEqual(loc["artifactLocation"]["uri"], path.as_uri())
        self.assertEqual(loc["region"]["startLine"], 2)

    def test_warn_only_keeps_inline_result(self) -> None:
        code, out, _ = run_cli([*self.args, *self.blocked, "--warn-only", "--format", "sarif"])
        self.assertEqual(code, 0)
        (result,) = json.loads(out)["runs"][0]["results"]
        loc = result["locations"][0]["physicalLocation"]
        self.assertEqual(loc["artifactLocation"]["uri"], "inline.sql")

    def test_allowed(self) -> None:
        code, out, _ = run_cli([*self.args, "--query", "SELECT COUNT(y) FROM t", "--format", "sarif"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["runs"][0]["results"], [])

    def test_version_fallback_when_not_installed(self) -> None:
        with mock.patch("sql_rewrite_scorecard.sarif.version", side_effect=PackageNotFoundError):
            self.assertEqual(_tool_version(), "0.0.0")

    def test_legacy_formats(self) -> None:
        args = self.args + self.blocked
        self.assertEqual(run_cli(args), run_cli([*args, "--format", "text"]))
        self.assertEqual(run_cli([*args, "--json"]), run_cli([*args, "--format", "json"]))
