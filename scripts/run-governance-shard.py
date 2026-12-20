#!/usr/bin/env python3
"""Run and verify exact deterministic shards of tests/governance."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys


def _parse_shard(value: str) -> tuple[int, int]:
    match = re.fullmatch(r"(\d+)/(\d+)", value)
    if match is None:
        raise ValueError(f"invalid shard specification: {value!r}")
    index, total = int(match.group(1)), int(match.group(2))
    if total < 2 or index >= total:
        raise ValueError(f"shard out of range: {value!r}")
    return index, total


def _collect_nodeids(targets: list[str]) -> list[str]:
    collector = (
        "import json, sys, pytest\n"
        "nodes = []\n"
        "class Plugin:\n"
        "    def pytest_collection_modifyitems(self, items):\n"
        "        nodes.extend(item.nodeid for item in items)\n"
        "code = pytest.main(['-q', '--collect-only', *sys.argv[1:]], plugins=[Plugin()])\n"
        "if code != 0:\n"
        "    raise SystemExit(code)\n"
        "print('GRAF_COLLECTED_JSON=' + json.dumps(nodes))\n"
    )
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    result = subprocess.run(
        [sys.executable, "-c", collector, *targets],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    if result.returncode != 0:
        sys.stderr.write(result.stdout + result.stderr)
        raise SystemExit(result.returncode or 1)
    marker = "GRAF_COLLECTED_JSON="
    payload = next(
        (line[len(marker):] for line in reversed(result.stdout.splitlines()) if line.startswith(marker)),
        None,
    )
    if payload is None:
        raise RuntimeError("missing collected nodeid list")
    nodes = json.loads(payload)
    if not nodes or any(not isinstance(node, str) or not node for node in nodes):
        raise RuntimeError("collected nodeid list is empty or invalid")
    if len(nodes) != len(set(nodes)):
        raise RuntimeError("collected nodeid list contains duplicates")
    return sorted(nodes)


def run_shard(shard: str, evidence_dir: Path, workers: int, targets: list[str]) -> int:
    index, total = _parse_shard(shard)
    if workers < 1 or workers > 8:
        raise ValueError(f"invalid worker count: {workers}")
    full_nodes = _collect_nodeids(targets)
    shard_nodes = full_nodes[index::total]
    if not shard_nodes:
        raise RuntimeError(f"shard {shard} selected zero tests")
    evidence_dir.mkdir(parents=True, exist_ok=True)
    (evidence_dir / f"governance-full-nodeids-{index}.txt").write_text(
        "\n".join(full_nodes) + "\n", encoding="utf-8"
    )
    (evidence_dir / f"governance-shard-nodeids-{index}.txt").write_text(
        "\n".join(shard_nodes) + "\n", encoding="utf-8"
    )
    command = [sys.executable, "-m", "pytest", "-q"]
    if workers > 1:
        command.extend(["-n", str(workers)])
    command.extend(shard_nodes)
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    completed = subprocess.run(command, env=env, check=False)
    return completed.returncode


def verify_shards(evidence_dir: Path, total: int) -> int:
    if total < 2:
        raise ValueError("total shards must be at least 2")
    by_name = {path.name: path for path in evidence_dir.rglob("*") if path.is_file()}
    full_lists: dict[int, list[str]] = {}
    union: list[str] = []
    for index in range(total):
        full_path = by_name.get(f"governance-full-nodeids-{index}.txt")
        shard_path = by_name.get(f"governance-shard-nodeids-{index}.txt")
        if full_path is None or shard_path is None:
            print(f"governance shard coverage evidence missing for shard {index}", file=sys.stderr)
            return 1
        full = [line for line in full_path.read_text(encoding="utf-8").splitlines() if line]
        shard = [line for line in shard_path.read_text(encoding="utf-8").splitlines() if line]
        if not full or not shard:
            print(f"governance shard coverage evidence empty for shard {index}", file=sys.stderr)
            return 1
        full_lists[index] = full
        union.extend(shard)
    digests = {tuple(sorted(nodes)) for nodes in full_lists.values()}
    if len(digests) != 1:
        print("governance shards collected different test sets", file=sys.stderr)
        return 1
    expected_nodes = sorted(full_lists[0])
    if len(union) != len(set(union)):
        print("governance shard union repeats test cases", file=sys.stderr)
        return 1
    if sorted(union) != expected_nodes:
        print("governance shard union does not cover the full governance test set", file=sys.stderr)
        return 1
    print(f"governance_shard_coverage=ok shards={total} tests={len(expected_nodes)}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--shard", help="Run shard index/total, e.g. 0/4")
    mode.add_argument("--verify", type=Path, help="Verify downloaded shard evidence directory")
    parser.add_argument("--evidence-dir", type=Path, help="Directory for shard coverage files")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--total", type=int, default=4)
    parser.add_argument("--target", nargs="+", default=["tests/governance"])
    args = parser.parse_args(argv)
    if args.verify is not None:
        return verify_shards(args.verify, args.total)
    if args.evidence_dir is None:
        parser.error("--evidence-dir is required with --shard")
    targets = [item for entry in args.target for item in entry.split() if item] or ["tests/governance"]
    return run_shard(args.shard, args.evidence_dir, args.workers, targets)


if __name__ == "__main__":
    raise SystemExit(main())
