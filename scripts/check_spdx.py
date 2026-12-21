# Copyright 2026 Zuhal Karadavut
# SPDX-License-Identifier: Apache-2.0

"""Verify that all tracked source files carry 2-line Apache-2.0 SPDX headers."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

EXPECTED_COPYRIGHT = "Copyright 2026 Zuhal Karadavut"
EXPECTED_SPDX = "SPDX-License-Identifier: Apache-2.0"

COMMENT_PREFIXES: dict[str, tuple[str, str]] = {
    ".py": ("# ", ""),
    ".ts": ("// ", ""),
    ".tsx": ("// ", ""),
    ".js": ("// ", ""),
    ".mjs": ("// ", ""),
    ".rs": ("// ", ""),
    ".lean": ("-- ", ""),
    ".sql": ("-- ", ""),
    ".css": ("/* ", " */"),
}

SKIP_PATHS = frozenset({"worker/worker-configuration.d.ts"})


def check_repository(root: Path) -> list[str]:
    proc = subprocess.run(
        ["git", "-C", str(root), "ls-files"],
        check=True,
        capture_output=True,
        text=True,
    )
    failures: list[str] = []
    for rel_raw in proc.stdout.splitlines():
        rel = rel_raw.strip().replace("\\", "/")
        if not rel or rel in SKIP_PATHS:
            continue
        ext = Path(rel).suffix.lower()
        if ext not in COMMENT_PREFIXES:
            continue
        full_path = root / rel
        if not full_path.is_file():
            continue
        text = full_path.read_text(encoding="utf-8")
        lines = text.splitlines()
        start = 1 if lines and lines[0].startswith("#!") else 0
        head = lines[start : start + 4]
        prefix, suffix = COMMENT_PREFIXES[ext]
        want_copyright = f"{prefix}{EXPECTED_COPYRIGHT}{suffix}"
        want_spdx = f"{prefix}{EXPECTED_SPDX}{suffix}"
        if len(head) < 2 or head[0] != want_copyright or head[1] != want_spdx:
            failures.append(f"{rel}: expected 2-line SPDX header ({want_copyright!r}, {want_spdx!r})")
    return failures


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    failures = check_repository(root)
    if failures:
        for msg in failures:
            print(f"SPDX check failed: {msg}", file=sys.stderr)
        return 1
    print("SPDX check passed: all tracked source files carry Apache-2.0 headers.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
