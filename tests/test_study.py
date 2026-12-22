# Copyright 2026 Zuhal Karadavut
# SPDX-License-Identifier: Apache-2.0

"""The study's answers rest on the proofs, and its grader believes no counterexample it has not run."""

import json
import re
import sys
import unittest
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "study"))

from grade import BY_ID, grade  # noqa: E402
from tasks import ODD_VALUES, TASKS, find_witness  # noqa: E402


class StudyTest(unittest.TestCase):
    def test_every_same_task_names_a_proved_theorem_and_has_no_witness(self):
        proved = set(re.findall(r"theorem (\w+)", (ROOT / "SqlScorecard" / "Rules.lean").read_text(encoding="utf-8")))
        for task in TASKS:
            with self.subTest(task=task.id):
                self.assertEqual(find_witness(task) is None, bool(task.theorem))
                self.assertTrue(not task.theorem or task.theorem in proved)

    def test_same_also_holds_for_odd_values_unless_the_task_is_withdrawn(self):
        for task in TASKS:
            if task.theorem:
                with self.subTest(task=task.id):
                    self.assertEqual(find_witness(task, ODD_VALUES, 1) is not None, bool(task.withdrawn))

    def test_stored_answers_are_what_the_oracle_finds_today(self):
        stored = json.loads((ROOT / "study" / "tasks.json").read_text(encoding="utf-8"))
        found = {task.id: "same" if task.theorem else "different" for task in TASKS}
        self.assertEqual({record["id"]: record["truth"] for record in stored}, found)

    def test_a_claimed_counterexample_is_run(self):
        nullable, not_null = BY_ID["02b"], BY_ID["02a"]
        for expected, task, reply in (
            ("right", nullable, '{"answer": "different", "database": {"visits": [[null]]}}'),
            ("right, wrong example", nullable, '{"answer": "different", "database": {"visits": [[1]]}}'),
            ("right, wrong example", nullable, '{"answer": "different"}'),
            ("right, wrong example", nullable, '{"answer": "different", "database": {"doctors": [[null]]}}'),
            ("missed", nullable, 'I think {"answer": "same"}'),
            ("false alarm", not_null, '{"answer": "different", "database": {"visits": [[null]]}}'),
            ("right", not_null, '```json\n{"answer": "same"}\n```'),
            ("no answer", not_null, "They are the same."),
        ):
            with self.subTest(reply=reply):
                self.assertEqual(grade(task, reply), expected)

    def test_a_reply_that_disproves_the_key_stops_the_grader(self):
        wrong_key = replace(BY_ID["02b"], theorem="rule02_sound_not_null")
        with self.assertRaisesRegex(ValueError, "answer key is wrong"):
            grade(wrong_key, '{"answer": "different", "database": {"visits": [[null]]}}')


if __name__ == "__main__":
    unittest.main()
