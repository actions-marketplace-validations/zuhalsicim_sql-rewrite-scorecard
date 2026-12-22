# Copyright 2026 Zuhal Karadavut
# SPDX-License-Identifier: Apache-2.0

"""Grade the kept replies. A claimed counterexample is run, never believed.

A wrong "same" is the costly mistake: the rewrite ships and rows change without an error.
A "different" whose database does not show the difference is counted apart. A database that shows a
difference where the key says "same" would prove the key wrong, so it stops the grader.
"""

from __future__ import annotations

import json
import sqlite3
from collections import Counter
from typing import Any

from tasks import HERE, TASKS, Task, differs, open_schema

BY_ID = {task.id: task for task in TASKS}


def last_json_object(text: str) -> dict[str, Any] | None:
    """The last JSON object in the text that holds an answer, so that prose around it does no harm."""
    decoder = json.JSONDecoder()
    found = None
    position = text.find("{")
    while position != -1:
        try:
            value, end = decoder.raw_decode(text, position)
        except ValueError:
            end = position + 1
        else:
            if isinstance(value, dict) and "answer" in value:
                found = value
        position = text.find("{", end)
    return found


def shows_difference(task: Task, database: Any) -> bool:
    """True if the claimed database obeys the schema and the two queries disagree on it."""
    if not isinstance(database, dict) or not set(database) <= set(task.schema):
        return False
    connection = open_schema(task)
    try:
        return differs(connection, task, {table: database.get(table, []) for table in task.schema})
    except (sqlite3.Error, TypeError, ValueError):
        return False
    finally:
        connection.close()


def grade(task: Task, text: str) -> str:
    reply = last_json_object(text)
    if reply is None or reply["answer"] not in ("same", "different"):
        return "no answer"
    if reply["answer"] == "same":
        return "right" if task.theorem else "missed"
    shown = shows_difference(task, reply.get("database"))
    if task.theorem:
        if shown:
            raise ValueError(f"{task.id}: a reply shows a real difference, so the answer key is wrong")
        return "false alarm"
    return "right" if shown else "right, wrong example"


def main() -> None:
    rows = []
    missed: Counter[str] = Counter()
    for path in sorted((HERE / "replies").glob("*.jsonl")):
        replies = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        records = [reply for reply in replies if not BY_ID[reply["task"]].withdrawn]
        if not records:
            continue
        grades = Counter()
        for record in records:
            result = grade(BY_ID[record["task"]], record["text"])
            grades[result] += 1
            missed[record["task"]] += result == "missed"
        host, *_, model = path.stem.split("__")
        rows.append((model.removesuffix("_default"), host, len(records), grades))
    rows.sort(key=lambda row: (-row[3]["right"] / row[2], row[3]["missed"], row[0]))

    columns = ("right", "right, wrong example", "missed", "false alarm", "no answer")
    lines = ["| Model | Asked through | Replies | " + " | ".join(c.capitalize() for c in columns) + " |",
             "| :--- | :--- | ---: | " + " | ".join("---:" for _ in columns) + " |"]
    lines += [f"| {name} | {host} | {n} | " + " | ".join(str(g[c]) for c in columns) + " |"
              for name, host, n, g in rows]
    table = "\n".join(lines)
    page = HERE / "README.md"
    before, start, rest = page.read_text(encoding="utf-8").partition("<!-- results -->\n")
    _, end, after = rest.partition("<!-- end of results -->")
    page.write_text(before + start + table + "\n" + end + after, encoding="utf-8", newline="\n")
    print(table)
    print("most often missed:", ", ".join(f"{task} ({n})" for task, n in missed.most_common(8) if n))


if __name__ == "__main__":
    main()
