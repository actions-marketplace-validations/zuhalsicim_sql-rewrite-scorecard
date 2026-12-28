# Copyright 2026 Zuhal Karadavut
# SPDX-License-Identifier: Apache-2.0

"""CLI report formats and blocking behavior."""

import json
import tempfile
import unittest
from pathlib import Path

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
        self.assertEqual(log["version"], "2.1.0")
        (run,) = log["runs"]
        self.assertEqual(run["tool"]["driver"]["name"], "sql-rewrite-gate")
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

    def test_legacy_formats(self) -> None:
        args = self.args + self.blocked
        self.assertEqual(run_cli(args), run_cli([*args, "--format", "text"]))
        self.assertEqual(run_cli([*args, "--json"]), run_cli([*args, "--format", "json"]))
