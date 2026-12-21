# Copyright 2026 Zuhal Karadavut
# SPDX-License-Identifier: Apache-2.0

"""Unit tests mirroring gate.py and cli.py (file scanning, rule filtering, JSON, and GitHub outputs)."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from schema_gate import (
    SUPPORTED_RULES,
    QueryFinding,
    ScanReport,
    load_schema_connection,
    parse_rules,
    scan_sql_path,
    scan_sql_text,
)

from tests._helpers import run_cli


class TestSchemaGateAndCLI(unittest.TestCase):
    def test_cli_inline_query_sound_and_blocked_exit_codes_and_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            schema = Path(tmp) / "schema.sql"
            schema.write_text(
                "\n".join(
                    [
                        "CREATE TABLE s (id INT NOT NULL);",
                        "CREATE TABLE m (id INT NOT NULL, x INT NOT NULL);",
                        "CREATE TABLE r (y INT NOT NULL);",
                        "CREATE TABLE nullable_r (y INT);",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )

            sound_query = "SELECT s.id FROM s LEFT JOIN m ON s.id = m.id WHERE s.id NOT IN (SELECT y FROM r)"
            code, out, err = run_cli(["--schema", str(schema), "--query", sound_query, "--json"])
            self.assertEqual(code, 0)
            self.assertEqual(err, "")
            payload = json.loads(out)
            self.assertEqual(payload["status"], "passed")
            self.assertTrue(payload["passed"])
            self.assertEqual(payload["checked_count"], 1)
            self.assertEqual(payload["blocked_count"], 0)
            self.assertEqual(len(payload["findings"]), 1)
            self.assertTrue(payload["findings"][0]["allowed"])
            self.assertEqual(payload["findings"][0]["outer_column"], "s.id")
            self.assertEqual(payload["findings"][0]["inner_column"], "r.y")

            unsafe_left_join = "SELECT s.id, m.x FROM s LEFT JOIN m ON s.id = m.id WHERE m.x NOT IN (SELECT y FROM r)"
            code, out, err = run_cli(["--schema", str(schema), "--query", unsafe_left_join, "--json"])
            self.assertEqual(code, 1)
            self.assertEqual(err, "")
            payload = json.loads(out)
            self.assertEqual(payload["status"], "blocked")
            self.assertFalse(payload["passed"])
            self.assertEqual(payload["checked_count"], 1)
            self.assertEqual(payload["blocked_count"], 1)
            self.assertFalse(payload["findings"][0]["allowed"])
            self.assertIn("outer join", payload["findings"][0]["reason"].lower())

            code_warn, out_warn, _ = run_cli(
                [
                    "--schema",
                    str(schema),
                    "--query",
                    unsafe_left_join,
                    "--warn-only",
                    "--json",
                ]
            )
            self.assertEqual(code_warn, 0)
            warn_payload = json.loads(out_warn)
            self.assertEqual(warn_payload["status"], "blocked")
            self.assertFalse(warn_payload["passed"])
            self.assertEqual(warn_payload["blocked_count"], 1)

            nullable_query = "SELECT m.x FROM m WHERE m.x NOT IN (SELECT y FROM nullable_r)"
            code_null, out_null, _ = run_cli(["--schema", str(schema), "--query", nullable_query])
            self.assertEqual(code_null, 1)
            self.assertIn("[BLOCK]", out_null)
            self.assertIn("nullable_r.y", out_null)

    def test_cli_multistatement_sql_file_quotes_comments_and_directory_scan(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            schema = root / "schema.sql"
            schema.write_text(
                "\n".join(
                    [
                        "CREATE TABLE l (id INT NOT NULL, x INT NOT NULL);",
                        "CREATE TABLE r (id INT NOT NULL, y INT NOT NULL);",
                        "CREATE TABLE s (id INT NOT NULL, y INT NOT NULL);",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            sql_dir = root / "queries"
            sub_dir = sql_dir / "nested"
            sub_dir.mkdir(parents=True)

            file_a = sql_dir / "01_safe.sql"
            file_a.write_text(
                "\n".join(
                    [
                        "-- comment with ; and NOT IN (SELECT y FROM r);",
                        "/* block comment ; NOT IN (SELECT y FROM r) */",
                        "SELECT 'literal;with;semicolons', l.x FROM l WHERE l.x NOT IN (1, 2);",
                        'SELECT "l"."x" FROM "l" WHERE "l"."x" NOT IN (SELECT y FROM r);',
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            file_b = sub_dir / "02_inner_left_join.sql"
            file_b.write_text(
                "\n".join(
                    [
                        "SELECT l.x FROM l",
                        "WHERE l.x NOT IN (SELECT s.y FROM r LEFT JOIN s ON r.id = s.id);",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )

            conn = load_schema_connection(schema)
            try:
                dir_findings = scan_sql_path(conn, sql_dir)
                self.assertEqual(len(dir_findings), 2)
                self.assertIsInstance(dir_findings[0], QueryFinding)
                self.assertTrue(dir_findings[0].allowed)
                self.assertEqual(dir_findings[0].line, 4)
                self.assertFalse(dir_findings[1].allowed)
                self.assertEqual(dir_findings[1].line, 1)
                self.assertIn("subquery", dir_findings[1].reason.lower())

                report = ScanReport(tuple(dir_findings))
                self.assertEqual(report.checked_count, 2)
                self.assertEqual(report.blocked_count, 1)
                self.assertFalse(report.passed)
            finally:
                conn.close()

            code, out, _ = run_cli(["--schema", str(schema), "--sql-file", str(sql_dir), "--json"])
            self.assertEqual(code, 1)
            payload = json.loads(out)
            self.assertEqual(payload["checked_count"], 2)
            self.assertEqual(payload["blocked_count"], 1)

            code_safe, out_safe, _ = run_cli(["--schema", str(schema), "--sql-file", str(file_a), "--json"])
            self.assertEqual(code_safe, 0)
            self.assertEqual(json.loads(out_safe)["checked_count"], 1)

    def test_cli_github_output_and_step_summary(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            schema = root / "schema.sql"
            schema.write_text(
                "CREATE TABLE s (id INT NOT NULL);\n"
                "CREATE TABLE m (id INT NOT NULL, x INT NOT NULL);\n"
                "CREATE TABLE r (y INT NOT NULL);\n",
                encoding="utf-8",
            )
            gh_output = root / "gh_output.txt"
            gh_summary = root / "gh_summary.md"

            unsafe_query = "SELECT s.id, m.x FROM s LEFT JOIN m ON s.id = m.id WHERE m.x NOT IN (SELECT y FROM r)"
            code, _, _ = run_cli(
                [
                    "--schema",
                    str(schema),
                    "--query",
                    unsafe_query,
                    "--github-output",
                    "--github-step-summary",
                ],
                env={
                    "GITHUB_OUTPUT": str(gh_output),
                    "GITHUB_STEP_SUMMARY": str(gh_summary),
                },
            )
            self.assertEqual(code, 1)

            out_lines = gh_output.read_text(encoding="utf-8").splitlines()
            kv = dict(line.split("=", 1) for line in out_lines)
            self.assertEqual(kv["status"], "blocked")
            self.assertEqual(kv["passed"], "false")
            self.assertEqual(kv["checked_count"], "1")
            self.assertEqual(kv["blocked_count"], "1")
            self.assertIn("1 blocked", kv["summary"])

            summary_md = gh_summary.read_text(encoding="utf-8")
            self.assertIn("### SQL 3VL Rewrite Guard", summary_md)
            self.assertIn("| Status | Rule | Lean Theorem | Source | Line | Expression | Reason |", summary_md)
            self.assertIn("| Blocked | `rule01` | `rule01_unsound_outer_null` |", summary_md)
            self.assertIn("`m.x NOT IN r.y`", summary_md)

    def test_scan_handles_aliases_union_cte_collation_and_fail_closed_expressions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            schema = Path(tmp) / "schema.sql"
            schema.write_text(
                "\n".join(
                    [
                        "CREATE TABLE s (id INT NOT NULL);",
                        "CREATE TABLE m (id INT NOT NULL, x INT NOT NULL);",
                        "CREATE TABLE r (id INT NOT NULL, y INT NOT NULL);",
                        "CREATE TABLE t_bin (k TEXT COLLATE BINARY NOT NULL);",
                        "CREATE TABLE t_nc (k TEXT COLLATE NOCASE NOT NULL);",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            conn = load_schema_connection(schema)
            try:
                self_join_sql = (
                    "SELECT m1.x, m2.x FROM m AS m1 LEFT JOIN m AS m2 ON m1.id = m2.id "
                    "WHERE m1.x NOT IN (SELECT y FROM r) AND m2.x NOT IN (SELECT y FROM r)"
                )
                findings = scan_sql_text(conn, self_join_sql)
                self.assertEqual(len(findings), 2)
                self.assertTrue(findings[0].allowed)
                self.assertFalse(findings[1].allowed)

                union_sql = (
                    "SELECT m.x FROM m WHERE m.x NOT IN ("
                    "SELECT y FROM r UNION SELECT m.x FROM s LEFT JOIN m ON s.id = m.id)"
                )
                union_findings = scan_sql_text(conn, union_sql)
                self.assertEqual(len(union_findings), 1)
                self.assertFalse(union_findings[0].allowed)

                cte_sql = (
                    "WITH j AS (SELECT s.id, m.x FROM s LEFT JOIN m ON s.id = m.id) "
                    "SELECT j.x FROM j WHERE j.x NOT IN (SELECT y FROM r)"
                )
                cte_findings = scan_sql_text(conn, cte_sql)
                self.assertEqual(len(cte_findings), 1)
                self.assertFalse(cte_findings[0].allowed)

                collation_sql = "SELECT k FROM t_bin WHERE k NOT IN (SELECT k FROM t_nc)"
                collation_findings = scan_sql_text(conn, collation_sql)
                self.assertEqual(len(collation_findings), 1)
                self.assertFalse(collation_findings[0].allowed)
                self.assertIn("collation", collation_findings[0].reason.lower())

                expr_sql = (
                    "SELECT m.x FROM m WHERE COALESCE(m.x, 0) NOT IN (SELECT y FROM r);"
                    "SELECT m.x FROM m WHERE m.x NOT IN (SELECT id, y FROM r);"
                    "SELECT m.x FROM m WHERE m.x NOT IN (SELECT y FROM r;"
                )
                expr_findings = scan_sql_text(conn, expr_sql)
                self.assertEqual(len(expr_findings), 3)
                self.assertTrue(all(not item.allowed for item in expr_findings))

                no_not_in = "SELECT m.x FROM m WHERE m.x = 1"
                self.assertEqual(scan_sql_text(conn, no_not_in), [])
            finally:
                conn.close()

    def test_cli_invalid_inputs_return_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            missing_schema = root / "does_not_exist.sql"
            code, _, err = run_cli(["--schema", str(missing_schema), "--query", "SELECT 1"])
            self.assertEqual(code, 2)
            self.assertIn("Schema file not found", err)

            bad_schema = root / "bad.sql"
            bad_schema.write_text("CREATE TABLE broken (;\n", encoding="utf-8")
            code, _, err = run_cli(["--schema", str(bad_schema), "--query", "SELECT 1"])
            self.assertEqual(code, 2)
            self.assertIn("Failed to load schema statement", err)

            good_schema = root / "good.sql"
            good_schema.write_text("CREATE TABLE l (x INT NOT NULL);\n", encoding="utf-8")
            missing_sql = root / "missing.sql"
            code, _, err = run_cli(["--schema", str(good_schema), "--sql-file", str(missing_sql)])
            self.assertEqual(code, 2)
            self.assertIn("SQL path not found", err)

            with self.assertRaises(SystemExit) as ctx_missing:
                run_cli(["--schema", str(good_schema)])
            self.assertEqual(ctx_missing.exception.code, 2)

            with self.assertRaises(SystemExit) as ctx_both:
                run_cli(
                    [
                        "--schema",
                        str(good_schema),
                        "--query",
                        "SELECT 1",
                        "--sql-file",
                        str(good_schema),
                    ]
                )
            self.assertEqual(ctx_both.exception.code, 2)

    def test_rules_cli_filtering_invalid_rules_json_and_step_summary(self) -> None:
        self.assertEqual(parse_rules("all"), frozenset(SUPPORTED_RULES))
        self.assertEqual(parse_rules("rule01, RULE05 ,rule07"), frozenset({"rule01", "rule05", "rule07"}))
        with self.assertRaises(ValueError):
            parse_rules("rule99")
        with self.assertRaises(ValueError):
            parse_rules("")
        with self.assertRaises(ValueError):
            parse_rules("rule01,,rule02")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            schema = root / "schema.sql"
            schema.write_text(
                "\n".join(
                    [
                        "CREATE TABLE s (id INT NOT NULL);",
                        "CREATE TABLE m (id INT NOT NULL, x INT NOT NULL, note TEXT);",
                        "CREATE TABLE r (y INT NOT NULL);",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            sql_file = root / "multi.sql"
            sql_file.write_text(
                "\n".join(
                    [
                        "SELECT COUNT(m.note) FROM m;",
                        "SELECT s.id FROM s LEFT JOIN m ON s.id = m.id WHERE m.x = 99;",
                        "SELECT s.id FROM s WHERE s.id NOT IN (1, NULL);",
                        "SELECT m.note FROM m WHERE m.note = 'a' OR m.note <> 'a';",
                        "SELECT m.note FROM m WHERE m.note = m.note;",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )

            code_bad, _, err_bad = run_cli(
                ["--schema", str(schema), "--sql-file", str(sql_file), "--rules", "rule01,bogus"]
            )
            self.assertEqual(code_bad, 1)
            self.assertIn("Unknown rule ID(s): bogus", err_bad)

            code_r1, out_r1, err_r1 = run_cli(
                ["--schema", str(schema), "--sql-file", str(sql_file), "--rules", "rule01", "--json"]
            )
            self.assertEqual(code_r1, 0)
            self.assertEqual(err_r1, "")
            payload_r1 = json.loads(out_r1)
            self.assertEqual(payload_r1["checked_count"], 0)
            self.assertEqual(payload_r1["blocked_count"], 0)

            code_sub, out_sub, _ = run_cli(
                ["--schema", str(schema), "--sql-file", str(sql_file), "--rules", "rule05,rule07", "--json"]
            )
            self.assertEqual(code_sub, 1)
            payload_sub = json.loads(out_sub)
            self.assertEqual(payload_sub["blocked_count"], 2)
            self.assertEqual({item["rule"] for item in payload_sub["findings"]}, {"rule05", "rule07"})
            self.assertEqual(
                {item["lean_theorem"] for item in payload_sub["findings"]},
                {"rule05_unsound_outer_join", "rule07_not_in_with_null_always_false"},
            )

            gh_summary = root / "summary.md"
            code_all, out_all, _ = run_cli(
                [
                    "--schema",
                    str(schema),
                    "--sql-file",
                    str(sql_file),
                    "--json",
                    "--github-step-summary",
                ],
                env={"GITHUB_STEP_SUMMARY": str(gh_summary)},
            )
            self.assertEqual(code_all, 1)
            payload_all = json.loads(out_all)
            self.assertEqual(payload_all["checked_count"], 5)
            self.assertEqual(payload_all["blocked_count"], 5)
            self.assertEqual(
                {item["rule"] for item in payload_all["findings"]},
                {"rule02", "rule04", "rule05", "rule07", "rule10"},
            )
            summary_md = gh_summary.read_text(encoding="utf-8")
            self.assertIn("| Status | Rule | Lean Theorem | Source | Line | Expression | Reason |", summary_md)
            self.assertIn("`rule02_unsound_nullable`", summary_md)
            self.assertIn("`rule04_unsound_nullable`", summary_md)
            self.assertIn("`rule05_unsound_outer_join`", summary_md)
            self.assertIn("`rule07_not_in_with_null_always_false`", summary_md)
            self.assertIn("`rule10_unsound_nullable`", summary_md)

            conn = load_schema_connection(schema)
            try:
                path_findings = scan_sql_path(conn, sql_file, rules=["rule02", "rule10"])
                self.assertEqual({item.rule for item in path_findings}, {"rule02", "rule10"})
            finally:
                conn.close()


if __name__ == "__main__":
    unittest.main()
