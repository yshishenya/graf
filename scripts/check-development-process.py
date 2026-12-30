#!/usr/bin/env python3
"""Run lightweight repository process checks (changelog fragments and CI evidence)."""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path


def run(root: Path, args: list[str]) -> int:
    return subprocess.run([sys.executable, *args], cwd=root, text=True).returncode


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()
    root = args.root.resolve()
    if args.self_test:
        if run(root, ["scripts/validate-ci-evidence.py", "dummy.json", "--self-test"]) != 0:
            return 1
        print("development-process self-test: OK")
        return 0
    if run(root, ["scripts/validate-changelog-fragments.py"]) != 0:
        return 1
    print("development-process: OK feature=repository-only")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
