#!/usr/bin/env python3
"""Drop old ``graf-release/retained`` image tags, never one a release may need.

Every deploy tags the images it ships (``release-images.py retain``) so a later
build cannot move them. Nothing ever removed those tags, so every release left
about 1.8 GB on the server for good. This keeps the images of the newest
attempts (the running release and its rollback baseline), every image a
container still uses, and the active attempt, and untags the rest. Dry-run is
the default; ``--execute`` removes. Output is counts only.
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

REPOSITORY = "graf-release/retained"
IMAGE_ID = re.compile(r"sha256:[0-9a-f]{64}")
ATTEMPT_ID = re.compile(r"[0-9a-f]{32}")


def docker(*args: str) -> str:
    return subprocess.run(
        ["docker", *args], check=True, capture_output=True, text=True
    ).stdout


def state_directory(explicit: str | None) -> Path:
    if explicit:
        return Path(explicit)
    path = subprocess.run(
        ["git", "rev-parse", "--git-path", "graf-release-images"],
        check=True, capture_output=True, text=True,
    ).stdout.strip()
    return Path(path).resolve()


def protected_attempts(state: Path, keep: int) -> list[Path]:
    attempts = state / "attempts"
    if not attempts.is_dir():
        raise SystemExit("prune_images_result=failed\nreason=attempts_missing")
    found = [p for p in attempts.iterdir() if p.is_dir() and ATTEMPT_ID.fullmatch(p.name)]
    found.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    chosen = found[:keep]
    pointer = state / "active.json"
    if pointer.is_file():
        match = re.search(r'"attempt"\s*:\s*"([0-9a-f]{32})"', pointer.read_text(encoding="utf-8"))
        if match and (attempts / match.group(1)).is_dir() and (attempts / match.group(1)) not in chosen:
            chosen.append(attempts / match.group(1))
    return chosen


def recorded_images(attempt: Path) -> set[str]:
    ids: set[str] = set()
    for record in attempt.glob("*.json"):
        ids.update(IMAGE_ID.findall(record.read_text(encoding="utf-8", errors="replace")))
    return ids


def containers_images() -> set[str]:
    names = docker("ps", "-aq").split()
    if not names:
        return set()
    return set(IMAGE_ID.findall(docker("inspect", "--format", "{{.Image}}", *names)))


def retained_tags() -> list[tuple[str, str]]:
    rows = docker("image", "ls", REPOSITORY, "--no-trunc", "--format", "{{.Tag}} {{.ID}}")
    return [tuple(line.split()) for line in rows.splitlines() if len(line.split()) == 2]


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--execute", action="store_true")
    parser.add_argument("--keep-attempts", type=int, default=5)
    parser.add_argument("--state-dir")
    args = parser.parse_args(argv)
    if args.keep_attempts < 2:
        print("prune_images_result=failed\nreason=keep_attempts_too_small", file=sys.stderr)
        return 2

    state = state_directory(args.state_dir)
    keep: set[str] = set()
    for attempt in protected_attempts(state, args.keep_attempts):
        keep |= recorded_images(attempt)
    keep |= containers_images()
    tags = retained_tags()
    if not keep and tags:
        # No record and no container: nothing is known to be safe to drop.
        print("prune_images_result=failed\nreason=nothing_protected", file=sys.stderr)
        return 2

    doomed = [(tag, image) for tag, image in tags if image not in keep]
    print(f"retained_count={len(tags)}")
    print(f"candidate_count={len(doomed)}")
    if not args.execute:
        print("prune_images_result=dry_run")
        return 0
    removed = failed = 0
    for tag, _ in doomed:
        try:
            # Untagging only: an image a container still uses is refused by docker.
            docker("image", "rm", f"{REPOSITORY}:{tag}")
            removed += 1
        except subprocess.CalledProcessError:
            failed += 1
    print(f"removed_count={removed}")
    if failed:
        print(f"failed_count={failed}")
        print("prune_images_result=partial_failure")
        return 3
    print("prune_images_result=pass")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
