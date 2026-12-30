#!/usr/bin/env python3
"""Pure Git history and PR identity helpers for recovering a PR's checked base."""
from __future__ import annotations

import hashlib
import json
import re
import subprocess


def _pr_identity(value: object) -> tuple[int, str, str, str]:
    if not isinstance(value, dict):
        raise ValueError("PR must be an object")
    number, head, base = value.get("number"), value.get("head"), value.get("base")
    if type(number) is not int or number <= 0:
        raise ValueError("PR number must be a positive integer")
    if not isinstance(head, dict) or not isinstance(base, dict):
        raise ValueError("PR head/base must be objects")
    for sha in (head.get("sha"), base.get("sha")):
        if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-fA-F]{40}", sha):
            raise ValueError("PR head/base must contain full SHAs")
    if not isinstance(base.get("ref"), str) or not base["ref"].strip():
        raise ValueError("PR base ref is required")
    return number, head["sha"].lower(), base["sha"].lower(), base["ref"]


def metadata_snapshot(pr: dict, repository: str) -> dict:
    """Project API data to identity and digests only; never persist PR text."""
    number, head, base, ref = _pr_identity(pr)
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository):
        raise ValueError("invalid repository")
    repos = [pr[side].get("repo") for side in ("head", "base")]
    if not all(isinstance(repo, dict) and isinstance(repo.get("full_name"), str)
               and re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo["full_name"]) for repo in repos):
        raise ValueError("PR repository identity is required")
    if repos[1]["full_name"] != repository:
        raise ValueError("PR base repository mismatch")
    if type(pr.get("merged")) is not bool or pr.get("state") not in {"open", "closed"}:
        raise ValueError("invalid PR state")
    if (pr["state"] == "closed") != pr["merged"]:
        raise ValueError("PR must be open or merged")
    merge = pr.get("merge_commit_sha")
    if merge is not None and (not isinstance(merge, str) or not re.fullmatch(r"[0-9a-f]{40}", merge)):
        raise ValueError("invalid merge SHA")
    if pr["merged"] and merge is None:
        raise ValueError("merged PR requires merge SHA")
    # GitHub computes an open PR's synthetic test merge asynchronously. Only
    # the real, immutable merge of a closed PR is part of source identity.
    if not pr["merged"]:
        merge = None
    if type(pr.get("commits")) is not int or not 1 <= pr["commits"] <= 1000:
        raise ValueError("invalid PR commit count")
    if not isinstance(pr.get("title"), str) or not pr["title"].strip():
        raise ValueError("current PR title must be a nonempty string")
    raw_body = pr.get("body")
    if raw_body is not None and not isinstance(raw_body, str):
        raise ValueError("current PR body must be a string or null")
    body_text = raw_body or ""
    digest = hashlib.sha256(json.dumps([pr["title"], body_text], ensure_ascii=True).encode()).hexdigest()
    return dict(repository=repository, pr_number=number, target_sha=head, api_base_sha=base,
                base_ref=ref, head_repository=repos[0]["full_name"], state=pr["state"],
                merged=pr["merged"], merge_commit_sha=merge, commits=pr["commits"], metadata_digest=digest)


def _git(*args: str) -> str:
    return subprocess.check_output(["git", *args], stderr=subprocess.DEVNULL).decode("ascii").strip()


def checked_base(pr: dict) -> str:
    """Recover the actual checked base without trusting today's master."""
    _, head, base, _ = _pr_identity(pr)
    if not pr["merged"]:
        return base
    merge, count = pr["merge_commit_sha"], pr["commits"]

    def linear_rows(sha: str, size: int, *, allow_squash: bool = False) -> list[list[str]]:
        rows = [row.split() for row in _git("rev-list", "--parents", f"--max-count={size}", sha).splitlines()]
        if (not rows or len(rows) > size or not rows[0] or rows[0][0] != sha
                or any(not row or any(not re.fullmatch(r"[0-9a-f]{40}", value) for value in row) for row in rows)
                or len({row[0] for row in rows}) != len(rows)):
            raise ValueError("invalid merge/source history output")
        for left, right in zip(rows, rows[1:]):
            if len(left) == 2 and left[1] != right[0]:
                raise ValueError("merge/source range must be contiguous")
        if len(rows) != size or any(len(row) != 2 for row in rows):
            if allow_squash:
                return []  # A squash may have fewer than N linear ancestors.
            raise ValueError("merge/source range must be linear")
        return rows

    def predecessor(sha: str, size: int) -> str:
        return linear_rows(sha, size)[-1][1]

    def is_ancestor(ancestor: str, descendant: str) -> bool:
        result = subprocess.run(
            ["git", "merge-base", "--is-ancestor", ancestor, descendant],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        ).returncode
        if result not in (0, 1):
            raise ValueError("cannot determine merge/source ancestry")
        return result == 0

    merge_rows = _git("rev-list", "--parents", "--max-count=1", merge).split()
    if len(merge_rows) == 3:
        merge_parent, merge_head = merge_rows[1:]
        merge_tree = _git("rev-parse", f"{merge}^{{tree}}")
        head_tree = _git("rev-parse", f"{head}^{{tree}}")
        source_merges = _git("rev-list", "--merges", "--parents", f"{merge_parent}..{head}").splitlines()
        if (
            merge_tree == head_tree
            and merge_head == head
            and is_ancestor(merge_parent, head)
            and (merge_parent == base or any(merge_parent in row.split()[2:] for row in source_merges))
            and int(_git("rev-list", "--count", f"{merge_parent}..{head}")) == count
        ):
            return merge_parent
        raise ValueError("merge/source range must be linear")
    merge_parent = predecessor(merge, 1)
    merge_tree = _git("rev-parse", f"{merge}^{{tree}}")
    head_tree = _git("rev-parse", f"{head}^{{tree}}")
    head_row = _git("rev-list", "--parents", "--max-count=1", head).split()
    source_merge = ""
    if len(head_row) == 2:
        source_merge = _git("rev-list", "--merges", "--max-count=1", f"{merge_parent}..{head}")
        if source_merge and not re.fullmatch(r"[0-9a-f]{40}", source_merge):
            raise ValueError("invalid source merge history output")
    if len(head_row) == 2 and not source_merge:
        source_rows = linear_rows(head, count)
        source_base = source_rows[-1][1]
        target_rows = linear_rows(merge, count, allow_squash=True)
        if target_rows and is_ancestor(source_base, target_rows[-1][1]):
            for (source, source_parent), (target, target_parent) in zip(
                reversed(source_rows), reversed(target_rows),
            ):
                expected = _git("merge-tree", "--write-tree", f"--merge-base={source_parent}",
                                target_parent, source)
                if not re.fullmatch(r"[0-9a-f]{40}", expected):
                    raise ValueError("invalid replay tree")
                if expected != _git("rev-parse", f"{target}^{{tree}}"):
                    break
            else:
                return source_base

        # A squash and a tampered replay can have identical final trees.
        # Accept aggregate proof only with an entirely independent target prefix.
        if not is_ancestor(source_base, merge_parent):
            raise ValueError("squash target does not descend from checked source base")
        prefix_count = int(_git("rev-list", "--count", f"{source_base}..{merge_parent}"))
        prefix_rows = linear_rows(merge_parent, prefix_count) if prefix_count else []
        if prefix_rows and prefix_rows[-1][1] != source_base:
            raise ValueError("squash target prefix differs from checked source base")

        def changed_paths(rows: list[list[str]]) -> set[str]:
            paths: set[str] = set()
            for commit, parent in rows:
                output = subprocess.check_output([
                    "git", "diff", "--no-ext-diff", "--no-textconv", "--name-only",
                    "--no-renames", "-z", parent, commit,
                ], stderr=subprocess.DEVNULL).decode("utf-8", errors="surrogateescape")
                if output:
                    names = output[:-1].split("\0")
                    if not output.endswith("\0") or "" in names:
                        raise ValueError("invalid merge/source path output")
                    paths.update(names)
            return paths

        source_paths, target_paths = changed_paths(source_rows), changed_paths(prefix_rows)
        for paths, other in ((source_paths, target_paths), (target_paths, source_paths)):
            for path in paths:
                while path:
                    if path in other:
                        raise ValueError("ambiguous squash overlaps checked source paths")
                    path = path.rpartition("/")[0]
        expected = _git("merge-tree", "--write-tree", f"--merge-base={source_base}", merge_parent, head)
        if not re.fullmatch(r"[0-9a-f]{40}", expected) or expected != merge_tree:
            raise ValueError("squash tree differs from checked source")
        return source_base

    if merge_tree != head_tree:
        # Synced source forms retain their separate exact-final-tree proof.
        raise ValueError("synced source requires the exact checked final tree")

    # Squash preserves a linear target even when the PR incorporated master
    # with a merge commit. Its exact parent/count/tree bind the checked range.
    squash_base = predecessor(merge, 1)
    if (_git("merge-base", squash_base, head) == squash_base
            and int(_git("rev-list", "--count", f"{squash_base}..{head}")) == count):
        return squash_base
    if len(head_row) == 3:
        # GitHub rebase may drop one terminal target-sync merge. Prove every
        # replay, not just the final tree: a later commit could hide tampering.
        source_tip, checked = head_row[1:]
        replay_count = count - 1
        if replay_count < 2 or not is_ancestor(predecessor(source_tip, replay_count), checked):
            raise ValueError("synced rebase source does not start on checked target")
        source_rows = _git(
            "rev-list", "--parents", f"--max-count={count + 1}", f"{checked}..{head}",
        ).splitlines()
        source_chain = _git(
            "rev-list", "--parents", f"--max-count={replay_count}", source_tip,
        ).splitlines()
        if len(source_rows) != count or source_rows != [" ".join(head_row), *source_chain]:
            raise ValueError("synced rebase source range differs from PR count")
        if predecessor(merge, replay_count) != checked:
            raise ValueError("synced rebase target does not start on checked base")
        target_chain = _git(
            "rev-list", "--parents", f"--max-count={replay_count}", merge,
        ).splitlines()
        if _git("merge-tree", "--write-tree", source_tip, checked) != head_tree:
            raise ValueError("synced rebase contains additional sync changes")
        for source_row, target_row in zip(reversed(source_chain), reversed(target_chain)):
            source, source_parent = source_row.split()
            target, target_parent = target_row.split()
            expected = _git(
                "merge-tree", "--write-tree", f"--merge-base={source_parent}",
                target_parent, source,
            )
            if expected != _git("rev-parse", f"{target}^{{tree}}"):
                raise ValueError("synced rebase replay differs from checked source")
        return checked
    raise ValueError("merge is not an exact squash or linear rebase of the checked range")
