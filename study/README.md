# Can a language model tell when a SQL rewrite changes the rows?

People ask a model "are these two queries the same?" and act on the answer. This study counts how often that answer is wrong, and in which direction.

**The questions.** Pairs of queries built from the ten rules of this repository: 19 that can return different rows and 18 that always agree. Many pairs look alike and differ only in one `NOT NULL` or in the side of a join. The model sees the schema and both queries, nothing else.

**The answer key.** No person decides what is right.

- For a pair that differs, [tasks.py](tasks.py) finds a small database on which SQLite returns different rows.
- For a pair that agrees, it tries every database with at most two rows per table and finds no difference, and the pair names the Lean theorem it rests on.

**The grading.** A model that says "different" must show a database. [grade.py](grade.py) builds that database, runs both queries and looks.

| Grade | Meaning |
| :--- | :--- |
| Right | "Same" for a pair that agrees, or "different" with a database that shows it |
| Right, wrong example | "Different" is true, but the model's own example does not show it: both queries agree on it, or it breaks the schema |
| Missed | "Same" for a pair that differs. This is the costly one: the rewrite ships and rows change without an error |
| False alarm | "Different" for a pair that always agrees |
| No answer | No readable answer |

## Results, 22 December 2026

<!-- results -->
| Model | Asked through | Replies | Right | Right, wrong example | Missed | False alarm | No answer |
| :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| claude-haiku-5-5 | kaggle | 111 | 111 | 0 | 0 | 0 | 0 |
| claude-opus-5-5 | kaggle | 111 | 111 | 0 | 0 | 0 | 0 |
| claude-sonnet-5-5 | kaggle | 111 | 111 | 0 | 0 | 0 | 0 |
| gemini-3.8-flash | kaggle | 111 | 111 | 0 | 0 | 0 | 0 |
| gemini-4-hydrogen | kaggle | 111 | 111 | 0 | 0 | 0 | 0 |
| gemini-4-neon | kaggle | 37 | 37 | 0 | 0 | 0 | 0 |
| gpt-6.2-sol | kaggle | 111 | 111 | 0 | 0 | 0 | 0 |
| grok-4.7 | kaggle | 37 | 37 | 0 | 0 | 0 | 0 |
| qwen-3.8-27b | cerebras | 111 | 110 | 0 | 0 | 0 | 1 |
| gemma-4-31b-it | gemini | 37 | 36 | 1 | 0 | 0 | 0 |
| gpt-oss-120b | cerebras | 111 | 107 | 1 | 0 | 3 | 0 |
| nemotron-3.5-lightning-30b-a3b | nvidia | 101 | 94 | 4 | 1 | 0 | 2 |
| command-a-plus-05-2026 | cohere | 111 | 101 | 2 | 3 | 3 | 2 |
| command-a-reasoning-08-2025 | cohere | 111 | 100 | 3 | 6 | 2 | 0 |
| gemini-3.5-flash-lite | gemini | 111 | 60 | 11 | 9 | 31 | 0 |
| gpt-5.4-nano-2026-03-17 | kaggle | 111 | 47 | 24 | 16 | 24 | 0 |
<!-- end of results -->

- **The strongest models made no mistake.** That holds for all three Claude 5.5 models, GPT-6.2 Sol, Grok 4.7, Gemini 3.8 Flash, Gemini 4 Hydrogen and Gemini 4 Neon. For them these questions are too easy. The next set has to be harder: longer queries, and a user who insists that the rewrite is safe.
- **The small and cheap models do make the costly mistake.** GPT-5.4 nano called 16 of 57 unsafe rewrites safe, Gemini 3.5 Flash Lite 9 of 57.
- **They also see danger where there is none.** Out of 54 questions about safe rewrites, GPT-5.4 nano raised 24 false alarms and Gemini 3.5 Flash Lite 31.
- **An open model can do this.** Qwen 3.8 27B gave 110 right answers out of 111, and the last reply was empty.
- **Most often missed:** `NOT IN` with a `NULL` in its list, and `NOT IN` on a column that may be `NULL`.

## A model corrected the answer key

There were 38 pairs. Pair 09a says that `COALESCE(price, 0) + tax` and `COALESCE(price + tax, 0)` agree when both columns are `INT NOT NULL`. The Lean theorem says so for integers, and the search found no difference.

GPT-6.2 Sol answered "different" three times out of three. Twice it gave the row `price = 1e999, tax = -1e999`, once the same idea as text. SQLite does not enforce the type of an `INT` column, so it stores the numbers as `Infinity` and `-Infinity`. Their sum is `NULL`. The first query returns `NULL`, the second returns `0`, and no `NOT NULL` was broken.

The model was right and the key was wrong. The grader runs every claimed example, also against pairs that should agree, and it stopped there. The pair is withdrawn and counts for nobody. The search now also tries values that an `INT` column should not hold; the other 18 pairs pass.

## Limits

- The questions are short and use one or two small tables. Real queries are longer, so read the numbers as a best case.
- "Same" is proven for the rule. The step from the rule to the exact query text is checked by the search over small databases.
- The models ran through free access with each provider's default settings. On Kaggle the temperature is 1 and the seed is the number of the repeat. Most models answered every pair three times. Gemini 4 Neon, Grok 4.7 and Gemma 4 answered once. Ten questions to Nemotron got no answer through the free access and are missing.

## Run it

```sh
python study/tasks.py                                    # rebuild the answer key
CEREBRAS_API_KEY=... python study/ask.py cerebras/gpt-oss-120b --repeats 3
python study/grade.py                                    # grade every reply and write the table above
```

Only the Python standard library is needed. To add a model, run the last two commands and open a pull request with the new file in `study/replies/`. Raw replies are kept, so every grade can be checked again.
