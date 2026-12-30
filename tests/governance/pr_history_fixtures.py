from __future__ import annotations

import copy
from pathlib import Path
import subprocess

import pytest


def git(root: Path, *args: str) -> str:
    return subprocess.check_output(
        ["git", *args], cwd=root, text=True, stderr=subprocess.STDOUT,
    ).strip()


@pytest.fixture
def snapshot(tmp_path: Path) -> tuple[Path, dict, dict]:
    git(tmp_path, "init", "-q")
    git(tmp_path, "config", "user.name", "History Contract")
    git(tmp_path, "config", "user.email", "history@example.test")
    (tmp_path / "README.md").write_text("base\n")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-qm", "base")
    base = git(tmp_path, "rev-parse", "HEAD")
    spec = tmp_path / "specs/211-example/spec.md"
    spec.parent.mkdir(parents=True)
    spec.write_text("example\n")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-qm", "feature")
    head = git(tmp_path, "rev-parse", "HEAD")
    current = {
        "number": 7, "state": "open", "head": {"sha": head},
        "base": {"sha": base, "ref": "master"},
        "title": "[F211] Проверить описание", "body": "Краткое русское описание\n",
    }
    event = {"number": 7, "pull_request": copy.deepcopy(current)}
    return tmp_path, event, current


def trusted_pr(current: dict) -> dict:
    value = copy.deepcopy(current)
    value.update(merged=False, merge_commit_sha=None, commits=1)
    value["base"]["repo"] = {"full_name": "example/project"}
    value["head"]["repo"] = {"full_name": "contributor/fork"}
    return value


def replay_history(snapshot_value, *, advance: bool = True):
    root, event, original = snapshot_value
    current = trusted_pr(original)
    base = current["base"]["sha"]
    sources = [current["head"]["sha"]]
    for index in range(2, 5):
        (root / "specs/211-example/spec.md").write_text(f"source revision {index}\n")
        git(root, "add", "specs/211-example/spec.md")
        git(root, "commit", "-qm", f"source {index}")
        sources.append(git(root, "rev-parse", "HEAD"))
    git(root, "checkout", "-q", "--detach", base)
    if advance:
        (root / "target-only.txt").write_text("independent target advance\n")
        git(root, "add", "target-only.txt")
        git(root, "commit", "-qm", "advance target")
    target_start = git(root, "rev-parse", "HEAD")
    targets = []
    for index, source in enumerate(sources):
        git(root, "cherry-pick", "--no-commit", source)
        git(root, "commit", "-qm", f"replayed {index}")
        targets.append(git(root, "rev-parse", "HEAD"))
    current.update(state="closed", merged=True, commits=4, merge_commit_sha=targets[-1])
    current["head"]["sha"] = sources[-1]
    current["body"] = "Краткое русское описание\n"
    current["base"]["sha"] = git(root, "commit-tree", "HEAD^{tree}", "-p", targets[-1], "-m", "later master")
    event.update(repository={"full_name": "example/project"}, pull_request=copy.deepcopy(current))
    git(root, "checkout", "-q", "--detach", base)
    return root, event, current, base, target_start, sources, targets
