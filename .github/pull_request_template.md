## Summary

State the mechanism changed, the SQL rewrite rule or Lean 4 theorem affected, and why the change is needed.

## Verification

- [ ] `lake build` and `lake env lean SqlScorecard/AxiomsCheck.lean` pass with zero `sorryAx` and zero `Classical.choice`
- [ ] `python -m unittest discover -s tests -v` passes
- [ ] `python examples/quickstart.py` and `python scripts/check_spdx.py` pass
- [ ] `ruff check .` and `vulture` pass with zero warnings
