# Contributing

Contributions that add machine-checked SQL rewrite rules, tighten parser or collation edge cases, or expand empirical engine audits are welcome.

## Local Setup

1. **Lean 4 proofs:** Install `elan` (`leanprover/lean4:v4.36.0` as pinned in `lean-toolchain`) and run:
   ```sh
   lake build
   lake env lean SqlScorecard/AxiomsCheck.lean
   ```
   Every theorem must compile with zero `sorry` and zero `Classical.choice`.

2. **Python schema gate and tests:** Requires Python 3.11 or newer. The core schema gate and oracle test suite use only the Python standard library:
   ```sh
   pip install -e ".[dev]"
   python -m unittest discover -s tests -v
   python examples/quickstart.py
   python scripts/check_spdx.py
   ```

3. **Static checks and workflow hygiene:**
   ```sh
   ruff check .
   vulture
   pylint --disable=all --enable=duplicate-code --fail-on=R0801 --min-similarity-lines=8 src/sql_rewrite_scorecard optimizer_audit.py schema_gate.py
   ```

## Standards

- Keep every Python module and test file under 450 lines with single, clear responsibilities.
- Include the two-line `Apache-2.0` SPDX header at the top of every `.py`, `.lean`, and `.sql` file, verified by `python scripts/check_spdx.py`.
- Fail closed in the schema gate whenever an expression, derived projection, or outer-join scope cannot be verified as non-nullable against the loaded DDL catalog.
- Use LF (`\n`) line endings across all files.
