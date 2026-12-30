from __future__ import annotations

import importlib.util
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pr_history_fixtures import git, replay_history, snapshot as snapshot, trusted_pr

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("pr_git_history", ROOT / "scripts/pr_git_history.py")
history = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(history)


@pytest.mark.parametrize("body_value", [None, "", "Короткое описание PR"])
def test_metadata_snapshot_accepts_empty_or_short_russian_body(snapshot, body_value) -> None:
    _root, _event, current = snapshot
    pr = trusted_pr(current)
    pr["body"] = body_value
    snap = history.metadata_snapshot(pr, "example/project")
    assert snap["repository"] == "example/project"
    assert snap["pr_number"] == 7
    assert snap["target_sha"] == pr["head"]["sha"]
    assert snap["merge_commit_sha"] is None
    assert "body" not in snap and "title" not in snap


def test_checked_base_returns_api_base_for_open_pr(snapshot, monkeypatch) -> None:
    root, _event, current = snapshot
    monkeypatch.chdir(root)
    pr = trusted_pr(current)
    assert history.checked_base(pr) == pr["base"]["sha"]


def test_checked_base_recovers_squash_merge(snapshot, monkeypatch) -> None:
    root, _event, current = snapshot
    monkeypatch.chdir(root)
    pr = trusted_pr(current)
    base, first = pr["base"]["sha"], pr["head"]["sha"]
    (root / "specs/211-example/spec.md").write_text("second source change\n")
    git(root, "add", "specs/211-example/spec.md")
    git(root, "commit", "-qm", "second source")
    head = git(root, "rev-parse", "HEAD")
    tree = git(root, "rev-parse", f"{head}^{{tree}}")
    merge = git(root, "commit-tree", tree, "-p", base, "-m", "squash")
    moved = git(root, "commit-tree", tree, "-p", merge, "-m", "later master")
    pr.update(state="closed", merged=True, merge_commit_sha=merge, commits=2)
    pr["head"]["sha"] = head
    pr["base"]["sha"] = moved
    assert history.checked_base(pr) == base


def test_checked_base_recovers_linear_rebase(snapshot, monkeypatch) -> None:
    root, _event, current, base, _start, _sources, _targets = replay_history(snapshot, advance=True)
    monkeypatch.chdir(root)
    assert history.checked_base(current) == base


def test_checked_base_recovers_merge_commit(snapshot, monkeypatch) -> None:
    root, _event, current = snapshot
    monkeypatch.chdir(root)
    pr = trusted_pr(current)
    base, head = pr["base"]["sha"], pr["head"]["sha"]
    tree = git(root, "rev-parse", f"{head}^{{tree}}")
    merge = git(root, "commit-tree", tree, "-p", base, "-p", head, "-m", "merge PR")
    pr.update(state="closed", merged=True, merge_commit_sha=merge, commits=1)
    assert history.checked_base(pr) == base


def test_checked_base_recovers_synced_rebase(snapshot, monkeypatch) -> None:
    root, _event, original = snapshot
    monkeypatch.chdir(root)
    pr = trusted_pr(original)
    base, first = pr["base"]["sha"], pr["head"]["sha"]
    sources = [first]
    for name in ("second.txt", "third.txt"):
        (root / name).write_text(name + "\n")
        git(root, "add", name)
        git(root, "commit", "-qm", name)
        sources.append(git(root, "rev-parse", "HEAD"))
    git(root, "checkout", "-q", "--detach", base)
    (root / "target.txt").write_text("target advance\n")
    git(root, "add", "target.txt")
    git(root, "commit", "-qm", "target advance")
    checked = git(root, "rev-parse", "HEAD")
    git(root, "checkout", "-q", "--detach", sources[-1])
    git(root, "merge", "--no-ff", "-qm", "sync target", checked)
    head = git(root, "rev-parse", "HEAD")
    git(root, "checkout", "-q", "--detach", checked)
    targets = []
    for source in sources:
        git(root, "cherry-pick", source)
        targets.append(git(root, "rev-parse", "HEAD"))
    pr.update(state="closed", merged=True, merge_commit_sha=targets[-1], commits=4)
    pr["head"]["sha"] = head
    pr["base"]["sha"] = git(root, "commit-tree", f"{targets[-1]}^{{tree}}", "-p", targets[-1], "-m", "later master")
    assert history.checked_base(pr) == checked
