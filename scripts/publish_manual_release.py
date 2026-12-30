#!/usr/bin/env python3
"""Tag and publish the release of a commit that `scripts/deploy.sh` has just deployed.

A manual deploy has no full-CI proof, but every release still gets a tag, a
GitHub Release and Russian notes (AGENTS.md). This takes the next free CalVer
number, builds the notes from the changelog fragments added since the previous
release and publishes them with the same safe-to-repeat code as `scripts/ship.py`.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import ship  # noqa: E402
import release_sha_proof as proof  # noqa: E402

MANUAL_LINE = (
    "- Выкладка выполнена вручную командой `scripts/deploy.sh` без ожидания полного CI; "
    "после неё `health/live` и `health/ready` отвечают 200."
)

GREEN_LINE = (
    "- Полный CI на выложенном коммите зелёный: `release-full` завершился `success` "
    "до выкладки; после выкладки `health/live` и `health/ready` отвечают 200."
)
FULL_CI_WORKFLOWS = ("release-full",)


def full_ci_green(repository: str, sha: str) -> bool:
    """True only when authoritative release-full ended with success on exactly this commit."""
    for workflow in FULL_CI_WORKFLOWS:
        result = subprocess.run(
            ["gh", "run", "list", "--repo", repository, "--workflow", workflow, "--limit", "30",
             "--json", "headSha,conclusion"],
            cwd=ship.ROOT, capture_output=True, text=True, check=False,
        )
        try:
            runs = json.loads(result.stdout) if result.returncode == 0 else []
        except ValueError:
            return False
        if not any(run.get("headSha") == sha and run.get("conclusion") == "success" for run in runs):
            return False
    return True


def notes_for_manual_release(repository: str, sha: str, version: str) -> tuple[Path, int, str]:
    """Same notes as a normal release, with the CI claim replaced by the true one."""
    path, count, previous = ship.release_material(repository, sha, version, "")
    lines = path.read_text(encoding="utf-8").splitlines()
    verification = GREEN_LINE if full_ci_green(repository, sha) else MANUAL_LINE
    replaced = [verification if line.startswith("- Полный CI") else line for line in lines]
    merged = merged_changes(previous, sha)
    if merged and "## Все изменения выпуска" not in replaced and not any(f"- {s}" in replaced for s in merged):
        section = ["## Все изменения выпуска", "", *(f"- {subject}" for subject in merged), ""]
        at = next((i for i, line in enumerate(replaced) if line.startswith("## Проверка")), len(replaced))
        replaced[at:at] = section
    path.write_text("\n".join(replaced) + "\n", encoding="utf-8")
    return path, count, previous


def merged_changes(previous: str, sha: str) -> list[str]:
    """Titles of every commit since the previous release, so a change without a fragment is still listed."""
    result = subprocess.run(
        ["git", "log", "--no-merges", "--pretty=%s", f"{previous}..{sha}"],
        cwd=ship.ROOT, capture_output=True, text=True, check=False,
    )
    if result.returncode != 0:
        return []
    return [line.strip() for line in result.stdout.splitlines() if line.strip()]


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    try:
        subprocess.run(["git", "fetch", "--quiet", "--tags", "origin", "master"], check=True, cwd=ship.ROOT)
        if args:
            # An already deployed commit: it must be a full SHA that master contains.
            sha = args[0]
            if not re.fullmatch(r"[0-9a-f]{40}", sha):
                raise ship.ShipError("нужен полный SHA коммита из 40 символов")
            if subprocess.run(["git", "merge-base", "--is-ancestor", sha, "origin/master"],
                              cwd=ship.ROOT).returncode != 0:
                raise ship.ShipError(f"коммит {sha[:12]} не входит в origin/master")
        else:
            sha = ship.out(["git", "rev-parse", "HEAD"])
            if sha != ship.out(["git", "rev-parse", "origin/master"]):
                raise ship.ShipError("без аргумента публикуется только текущий origin/master")
        repository = proof.repository_from_origin()
        version = ship.next_version(repository)
        ship.require_version_free(repository, version, sha)
        notes, count, previous = notes_for_manual_release(repository, sha, version)
        ship.publish(repository, version, sha, notes)
    except ship.ShipError as error:
        print(f"publish_result=failed reason={error}", file=sys.stderr)
        return 1
    print(f"publish_result=pass version={version} source_sha={sha} previous={previous} fragments={count}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
