# Copyright 2026 Zuhal Karadavut
# SPDX-License-Identifier: Apache-2.0

"""Put the study's questions to the models that Kaggle lends to a benchmark task notebook.

Kaggle's proxy exists only inside such a notebook, so this file takes the place of ask.py there:

    !git clone --quiet https://github.com/zuhalsicim/sql-rewrite-scorecard /tmp/scorecard
    !python /tmp/scorecard/study/on_kaggle.py --repeats 3 openai/gpt-6.2-sol xai/grok-4.7

The models of one call run one after the other. For every request the proxy sets aside the price of the
longest possible answer, up to 5 dollars, so several large models at once block each other. A request
that is refused for that reason waits and tries again. Replies that are already in study/replies/ are
kept and not asked again. The files land in replies/ in the notebook's output.
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path
from typing import Any

import kaggle_benchmarks as kbench
from ask import prompt_for, reply_file, unanswered
from tasks import HERE

SPENDING_CAP = 2_000_000_000  # nanodollars of Kaggle's free allowance, for one model in one run
QUOTA_WAITS, QUOTA_WAIT_S = 20, 15


def patient_prompt(llm: Any, text: str, seed: int) -> str:
    """One question. The client's own defaults are seed 0 and temperature 0, which would repeat one answer."""
    for _ in range(QUOTA_WAITS):
        try:
            return llm.prompt(text, seed=seed, temperature=1.0)
        except Exception as error:  # noqa: BLE001  the proxy's client raises many kinds
            if "exceeds your available quota" not in str(error):
                raise
            time.sleep(QUOTA_WAIT_S)
    raise TimeoutError("the allowance stayed blocked")


def ask_all(model: str, repeats: int) -> None:
    llm = kbench.llms[model]
    name = reply_file(f"kaggle/{model}")
    kept, todo = unanswered(HERE / "replies" / name, repeats)
    spent = failures = 0
    path = Path("replies") / name
    path.parent.mkdir(exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as out:
        out.writelines(json.dumps(record) + "\n" for record in kept)
        for task, repeat in todo:
            if spent > SPENDING_CAP:
                print(f"{model}: stopped at the spending cap, repeat {repeat}, task {task.id}", flush=True)
                break
            started = time.monotonic()
            with kbench.chats.new(f"{task.id} {repeat}") as chat:
                try:
                    text = patient_prompt(llm, prompt_for(task), repeat)
                except Exception as error:  # noqa: BLE001  the proxy's client raises many kinds
                    failures += 1
                    print(f"{model} {task.id}: {type(error).__name__} {str(error)[:200]}", flush=True)
                    continue
            cost = chat.usage.total_cost_nanodollars or 0
            spent += cost
            usage = {"prompt_tokens": chat.usage.input_tokens, "completion_tokens": chat.usage.output_tokens}
            record = {
                "task": task.id, "repeat": repeat, "text": text, "served_as": llm.model,
                "seconds": round(time.monotonic() - started, 1), "usage": {**usage, "nanodollars": cost},
                "asked_on": time.strftime("%Y-%m-%d", time.gmtime()),
            }
            out.write(json.dumps(record) + "\n")
            out.flush()
    print(f"{model}: {len(kept)} kept, {failures} failed, {spent / 1e9:.2f} dollars of the allowance", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("models", nargs="+")
    parser.add_argument("--repeats", type=int, default=1)
    args = parser.parse_args()
    for model in args.models:
        ask_all(model, args.repeats)


if __name__ == "__main__":
    main()
