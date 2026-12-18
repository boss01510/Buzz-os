#!/usr/bin/env python3
"""Compare a build artifact against a saved baseline for reproducibility (build rule 5).

First run saves the baseline; later runs must match it exactly.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys


def compare(baseline: Path, current: Path) -> list[str]:
    base_lines = baseline.read_text(encoding="utf-8").splitlines()
    cur_lines = current.read_text(encoding="utf-8").splitlines()
    if base_lines == cur_lines:
        return []
    base_set, cur_set = set(base_lines), set(cur_lines)
    diffs = [f"only in baseline: {line}" for line in sorted(base_set - cur_set)[:20]]
    diffs += [f"only in current: {line}" for line in sorted(cur_set - base_set)[:20]]
    return diffs or ["same lines but different order"]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", required=True, type=Path)
    parser.add_argument("--current", required=True, type=Path)
    args = parser.parse_args(argv)

    if not args.current.is_file():
        print(f"[ERROR] Missing current artifact: {args.current}", file=sys.stderr)
        return 1
    if not args.baseline.is_file():
        args.baseline.parent.mkdir(parents=True, exist_ok=True)
        args.baseline.write_text(
            args.current.read_text(encoding="utf-8"), encoding="utf-8"
        )
        print(f"[INFO] Baseline saved: {args.baseline} (rebuild to compare)")
        return 0

    diffs = compare(args.baseline, args.current)
    if diffs:
        print(f"[FAIL] {args.current.name} is not reproducible:", file=sys.stderr)
        for diff in diffs:
            print(f"  {diff}", file=sys.stderr)
        return 1
    print(f"[PASS] {args.current.name} matches baseline.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
