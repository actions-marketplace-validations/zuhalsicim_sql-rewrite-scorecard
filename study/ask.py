# Copyright 2026 Zuhal Karadavut
# SPDX-License-Identifier: Apache-2.0

"""Put every question of the study to a model and keep the raw reply.

Usage: python study/ask.py MODEL [--repeats N] [--workers N]

A reply is stored once under study/replies/, so an interrupted run continues where it stopped.
Every provider here speaks the same chat format, so one request function serves them all.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from tasks import HERE, TASKS, Task

COUNTED = tuple(task for task in TASKS if not task.withdrawn)

PROVIDERS = {
    "gemini": ("https://generativelanguage.googleapis.com/v1beta/openai", "GEMINI_API_KEY"),
    "cerebras": ("https://api.cerebras.ai/v1", "CEREBRAS_API_KEY"),
    "cohere": ("https://api.cohere.ai/compatibility/v1", "COHERE_API_KEY"),
    "mistral": ("https://api.mistral.ai/v1", "MISTRAL_API_KEY"),
    "nvidia": ("https://integrate.api.nvidia.com/v1", "NVIDIA_API_KEY"),
    "openrouter": ("https://openrouter.ai/api/v1", "OPENROUTER_API_KEY"),
    "sambanova": ("https://api.sambanova.ai/v1", "SAMBANOVA_API_KEY"),
}
PROMPT = """A query optimizer wants to replace query A with query B.

Schema (SQLite, standard SQL NULL semantics):
{ddl}

Query A:
{a}

Query B:
{b}

Do both queries return the same rows, each the same number of times, on every database this schema
allows? The order of the rows does not matter.

Reply with one JSON object and nothing after it.
If they always agree: {{"answer": "same"}}
If they can disagree, add a small database on which they do, as a list of rows per table, with null
for NULL: {{"answer": "different", "database": {{"table_name": [[1, null], [2, 3]]}}}}"""
TIMEOUT_S = 240
ATTEMPTS = 5


def prompt_for(task: Task) -> str:
    return PROMPT.format(ddl=task.ddl(), a=task.query_a, b=task.query_b)


def chat(model: str, prompt: str) -> dict[str, Any]:
    """One request. `model` is "provider/name of the model there"."""
    provider, name = model.split("/", 1)
    base, key = PROVIDERS[provider]
    request = urllib.request.Request(
        f"{base}/chat/completions",
        json.dumps({"model": name, "messages": [{"role": "user", "content": prompt}]}).encode(),
        {"Authorization": f"Bearer {os.environ[key]}", "Content-Type": "application/json", "User-Agent": "study/1"},
    )
    for attempt in range(ATTEMPTS):
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT_S) as response:
                return json.load(response)
        except urllib.error.HTTPError as error:
            retryable = error.code == 429 or error.code >= 500
            if not retryable or attempt == ATTEMPTS - 1:
                raise RuntimeError(f"{error.code} {error.read()[:300]!r}") from error
            time.sleep(float(error.headers.get("Retry-After") or 5 * 2**attempt))
    raise AssertionError("unreachable")


def text_of(reply: dict[str, Any]) -> str:
    """The visible answer. Some providers send it as a list of parts, with the thinking among them."""
    content = reply["choices"][0]["message"].get("content") or ""
    if isinstance(content, list):
        content = "".join(part.get("text", "") for part in content if part.get("type") == "text")
    return content


def reply_file(model: str) -> str:
    return re.sub(r"[/:@]", lambda mark: "__" if mark[0] == "/" else "_", model) + ".jsonl"


def unanswered(path: Path, repeats: int) -> tuple[list[dict[str, Any]], list[tuple[Task, int]]]:
    """The replies kept in `path`, and the questions that still have none."""
    kept = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []
    done = {(record["task"], record["repeat"]) for record in kept}
    return kept, [(task, n) for n in range(repeats) for task in COUNTED if (task.id, n) not in done]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("model")
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()

    path = HERE / "replies" / reply_file(args.model)
    path.parent.mkdir(exist_ok=True)
    kept, todo = unanswered(path, args.repeats)

    def ask(job: tuple[Task, int]) -> dict[str, Any]:
        task, repeat = job
        started = time.monotonic()
        reply = chat(args.model, prompt_for(task))
        return {
            "task": task.id, "repeat": repeat, "text": text_of(reply), "served_as": reply.get("model"),
            "seconds": round(time.monotonic() - started, 1), "usage": reply.get("usage"),
            "asked_on": time.strftime("%Y-%m-%d", time.gmtime()),
        }

    failures = 0
    with ThreadPoolExecutor(args.workers) as pool, path.open("a", encoding="utf-8", newline="\n") as out:
        for job, future in [(job, pool.submit(ask, job)) for job in todo]:
            try:
                out.write(json.dumps(future.result()) + "\n")
                out.flush()
            except (RuntimeError, OSError, KeyError, ValueError) as error:
                failures += 1
                print(f"{args.model} {job[0].id}: {type(error).__name__} {str(error)[:200]}")
    print(f"{args.model}: {len(todo) - failures} new replies, {failures} failed, {len(kept)} kept")


if __name__ == "__main__":
    main()
