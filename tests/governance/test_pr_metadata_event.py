from __future__ import annotations

import copy
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import textwrap

import pytest


ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/validate-pr-metadata.py"


def git(root: Path, *args: str) -> str:
    return subprocess.check_output(
        ["git", *args], cwd=root, text=True, stderr=subprocess.STDOUT,
    ).strip()


def body(sha: str, features: str = "F211") -> str:
    return f"""## Feature identity
- Feature ID: `{features}`
- Umbrella issue: `#6850`
- Spec task IDs: `T038`
## Как проверено
- `pytest -q tests/governance`: passed
- Exact source SHA: `{sha}`
## Risk / validation lane
- Lane: high-risk-product
## Issues
- Refs #6850
## Legacy Impact
- Classification: `untouched`
## Перед merge
- evidence recorded
"""


@pytest.fixture
def snapshot(tmp_path: Path) -> tuple[Path, dict, dict]:
    git(tmp_path, "init", "-q")
    git(tmp_path, "config", "user.name", "Metadata Contract")
    git(tmp_path, "config", "user.email", "metadata@example.test")
    script = tmp_path / "scripts/validate-pr-metadata.py"
    script.parent.mkdir()
    shutil.copyfile(SCRIPT, script)
    shutil.copyfile(ROOT / "scripts/validate-legacy-impact.py", script.with_name("validate-legacy-impact.py"))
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
        "title": "[F211] Проверить описание", "body": body(head),
    }
    event = {"number": 7, "pull_request": copy.deepcopy(current)}
    return tmp_path, event, current


def run_event(root: Path, event: object, current: object) -> subprocess.CompletedProcess[str]:
    event_path, current_path = root / "event.json", root / "current-pr.json"
    event_path.write_text(json.dumps(event))
    current_path.write_text(json.dumps(current))
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--event", str(event_path),
         "--current-pr", str(current_path)],
        cwd=root, text=True, capture_output=True,
    )


def test_event_mode_and_old_cli_accept_same_contract(snapshot) -> None:
    root, event, current = snapshot
    result = run_event(root, event, current)
    assert result.returncode == 0, result.stderr
    assert result.stdout == "pr-metadata: OK\n"
    path = root / "body.md"
    path.write_text(current["body"])
    old = subprocess.run(
        [sys.executable, str(SCRIPT), str(path), "--feature-id", "211",
         "--expected-sha", current["head"]["sha"], "--title", current["title"]],
        cwd=root, text=True, capture_output=True,
    )
    assert old.returncode == 0, old.stderr
    assert old.stdout == result.stdout


@pytest.mark.parametrize("field", ["title", "body"])
def test_current_text_wins_in_both_directions(snapshot, field: str) -> None:
    root, event, current = snapshot
    valid = current[field]
    current[field] = "untrusted-current-text"
    rejected = run_event(root, event, current)
    assert rejected.returncode == 1
    assert "untrusted-current-text" not in rejected.stdout + rejected.stderr
    current[field] = valid
    event["pull_request"][field] = "stale-event-text"
    assert run_event(root, event, current).returncode == 0


@pytest.mark.parametrize(("target", "path", "value"), [
    ("event", "number", True),
    ("event", "number", 8),
    ("event", "pull_request", []),
    ("event", "pull_request.number", True),
    ("event", "pull_request.head.sha", "HEAD"),
    ("current", "number", True),
    ("current", "number", 0),
    ("current", "number", 8),
    ("current", "number", "7"),
    ("current", "head", None),
    ("current", "head.sha", "f" * 40),
    ("current", "base.sha", "f" * 40),
    ("current", "base.ref", "other"),
    ("current", "base.ref", []),
    ("current", "state", "closed"),
    ("current", "title", None),
    ("current", "body", {}),
])
def test_invalid_or_changed_identity_fails_closed(snapshot, target, path, value) -> None:
    root, event, current = snapshot
    parent = event if target == "event" else current
    *keys, field = path.split(".")
    for key in keys:
        parent = parent[key]
    parent[field] = value
    result = run_event(root, event, current)
    assert result.returncode == 1
    assert "Traceback" not in result.stderr
    if isinstance(current.get("body"), str):
        assert current["body"] not in result.stderr


@pytest.mark.parametrize(("target", "payload"), [
    ("event", b"[]"), ("current", b"[]"), ("event", b"{"),
    ("current", b"{private-response"), ("current", b"\xff"),
    ("current", b"[" * 2000 + b"]" * 2000),
    ("event", None), ("current", None),
])
def test_unreadable_json_has_bounded_diagnostics(snapshot, target, payload) -> None:
    root, event, current = snapshot
    assert run_event(root, event, current).returncode == 0
    path = root / ("event.json" if target == "event" else "current-pr.json")
    if payload is None:
        path.unlink()
    else:
        path.write_bytes(payload)
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--event", str(root / "event.json"),
         "--current-pr", str(root / "current-pr.json")],
        cwd=root, text=True, capture_output=True,
    )
    assert result.returncode == 1
    assert "private-response" not in result.stderr
    assert "Traceback" not in result.stderr


def test_bad_metadata_values_do_not_escape_or_leak(snapshot) -> None:
    root, event, current = snapshot
    current["body"] = current["body"].replace("Refs #6850", "Refs #" + "9" * 5000)
    result = run_event(root, event, current)
    assert result.returncode == 1
    assert "Traceback" not in result.stderr
    current["body"] = body(current["head"]["sha"])
    current["title"] = "[F" + "9" * 5000 + "]"
    result = run_event(root, event, current)
    assert result.returncode == 1
    assert len(result.stderr) < 500


@pytest.mark.parametrize("kind", ["missing-base", "unrelated-base", "wrong-checkout"])
def test_git_identity_and_history_are_required(snapshot, kind: str) -> None:
    root, event, current = snapshot
    if kind == "wrong-checkout":
        git(root, "checkout", "-q", "--detach", current["base"]["sha"])
    else:
        base = "f" * 40 if kind == "missing-base" else git(root, "commit-tree", "HEAD^{tree}", "-m", "other root")
        event["pull_request"]["base"]["sha"] = current["base"]["sha"] = base
    assert run_event(root, event, current).returncode == 1


def test_real_diff_handles_rename_deletion_and_moving_default(snapshot) -> None:
    root, event, current = snapshot
    deleted = root / "changes/unreleased/F214.yaml"
    deleted.parent.mkdir(parents=True)
    deleted.write_text("retired fragment\n")
    git(root, "add", ".")
    git(root, "commit", "-qm", "fragment base")
    base = git(root, "rev-parse", "HEAD")
    deleted.unlink()
    spec = root / "specs/211-example/spec.md"
    destination = root / "specs/212-renamed/spec.md"
    destination.parent.mkdir()
    spec.rename(destination)
    fragment = root / "changes/releases/v2026.09.09.1/F213.yaml"
    fragment.parent.mkdir(parents=True)
    fragment.write_text("release\n")
    git(root, "add", ".")
    git(root, "commit", "-qm", "rename and release")
    current["base"]["sha"] = base
    current["head"]["sha"] = git(root, "rev-parse", "HEAD")
    current["body"] = body(current["head"]["sha"], "F211 F212 F213 F214")
    current["title"] = "[F211][F212][F213][F214] Переименовать фичу"
    event["pull_request"] = copy.deepcopy(current)
    for default in (base, current["head"]["sha"]):
        git(root, "update-ref", "refs/remotes/origin/master", default)
        assert run_event(root, event, current).returncode == 0
    current["body"] = body(current["head"]["sha"], "F212 F213 F214")
    assert run_event(root, event, current).returncode == 1
    current["body"] = body(current["head"]["sha"], "F211 F212 F213")
    assert run_event(root, event, current).returncode == 1


def test_scoped_diff_does_not_parse_newlines_as_feature_paths(snapshot) -> None:
    root, event, current = snapshot
    base = git(root, "rev-parse", "HEAD")
    for name in ("notes\nspecs/999-injected/file.txt", "changes/unreleased/F999.yaml\n"):
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("not a feature path\n")
    git(root, "add", ".")
    git(root, "commit", "-qm", "scoped")
    current["base"]["sha"] = base
    current["head"]["sha"] = git(root, "rev-parse", "HEAD")
    current["title"] = "docs: Уточнить заметки"
    current["body"] = body(current["head"]["sha"], "scoped")
    event["pull_request"] = copy.deepcopy(current)
    assert run_event(root, event, current).returncode == 0
    path = root / "body.md"
    path.write_text(current["body"])
    old = subprocess.run(
        [sys.executable, str(SCRIPT), str(path), "--feature-id", "scoped", "--scoped",
         "--title", current["title"], "--expected-sha", current["head"]["sha"]],
        cwd=root, text=True, capture_output=True,
    )
    assert old.returncode == 0, old.stderr
    current["title"] = "   "
    assert run_event(root, event, current).returncode == 1
    current["title"] = "docs: Уточнить заметки"
    current["body"] = body(current["head"]["sha"])
    assert run_event(root, event, current).returncode == 1


@pytest.mark.parametrize("options", [
    ["--event", "event.json"], ["--current-pr", "current-pr.json"],
    ["--event", "event.json", "--current-pr", "current-pr.json", "--scoped"],
    ["--event", "event.json", "--current-pr", "current-pr.json", "--self-test"],
])
def test_event_options_cannot_skip_validation(tmp_path, options) -> None:
    result = subprocess.run(
        [sys.executable, str(SCRIPT), *options], cwd=tmp_path, text=True, capture_output=True,
    )
    assert result.returncode == 2


def test_metadata_workflow_is_trusted_read_only_and_bounded() -> None:
    source = (ROOT / ".github/workflows/pr-metadata.yml").read_text()
    for marker in (
        "name: pr-metadata", "pull_request_target:", "branches: [master]",
        "types: [opened, synchronize, reopened, ready_for_review, edited, closed]",
        "contents: read", "pull-requests: read", "timeout-minutes: 5",
        "group: graf-pr-metadata-${{ github.event.pull_request.number }}",
        "cancel-in-progress: true", "fetch-depth: 0", "persist-credentials: false",
        "uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1",
        "ref: ${{ github.workflow_sha }}", "python3 -I scripts/validate-pr-metadata.py",
        "retention-days: 90", "--current-pr-after",
    ):
        assert marker in source
    for forbidden in (
        "  pull_request:", "merge_group:", "workflow_dispatch:", "paths:",
        "paths-ignore:", "if:", "continue-on-error:", "secrets.", ": write",
        "ci-local.sh", "pytest", "specify", "pip install",
        "github.event.pull_request.title", "github.event.pull_request.body",
    ):
        assert forbidden not in source
    assert source.count("uses:") == 2
    assert source.count("run: |") == 5
    fetch = source.split("- name: Fetch current PR\n", 1)[1].split("\n      - ", 1)[0]
    assert "GH_TOKEN: ${{ github.token }}" in fetch
    assert "PR_NUMBER: ${{ github.event.pull_request.number }}" in fetch
    assert source.count("GH_TOKEN:") == 2
    assert "Validate pull request metadata" not in (ROOT / ".github/workflows/governance-fast.yml").read_text()


@pytest.mark.parametrize("mode", ["valid", "api-error", "malformed", "invalid-number", "injection", "pr-code", "second-api-error", "body-race"])
def test_actual_workflow_shell_with_current_api_and_fork(snapshot, mode) -> None:
    root, event, current = snapshot
    source = (ROOT / ".github/workflows/pr-metadata.yml").read_text()
    current = trusted_pr(current)
    if mode == "pr-code":
        (root / "scripts/validate-pr-metadata.py").write_text("from pathlib import Path; Path('injected').touch()")
        (root / "sitecustomize.py").write_text("from pathlib import Path; Path('injected').touch()")
        git(root, "add", ".")
        git(root, "commit", "-qm", "untrusted PR policy")
        current["head"]["sha"] = git(root, "rev-parse", "HEAD")
        current["body"] = body(current["head"]["sha"])
        current["commits"] = 2
    event.update(repository={"full_name": "example/project"}, pull_request=copy.deepcopy(current))
    event["pull_request"]["body"] = "stale event text"
    git(root, "checkout", "-q", "--detach", current["base"]["sha"])
    if mode == "injection":
        payload = "$(touch injected); `touch injected`; ::error::private-text"
        current["title"] += " " + payload
        current["body"] += payload
    (root / "event.json").write_text(json.dumps(event))
    response = root / "response.json"
    response.write_text("{private-response" if mode == "malformed" else json.dumps(current))
    gh = root / "bin/gh"
    gh.parent.mkdir()
    gh.write_text(
        '#!/usr/bin/env bash\nset -euo pipefail\n'
        '[[ "$*" == "api repos/example/project/pulls/7" ]] || exit 90\n'
        'if [[ "$FAKE_API_MODE" == "api-error" ]]; then\n'
        '  printf "private-response" >&2; exit 1\nfi\n'
        'if [[ -e "$RUNNER_TEMP/fetched" ]]; then\n'
        '  [[ "$FAKE_API_MODE" != "second-api-error" ]] || exit 1\n'
        '  if [[ "$FAKE_API_MODE" == "body-race" ]]; then cat "$FIXTURE_AFTER"; exit 0; fi\n'
        'fi\ntouch "$RUNNER_TEMP/fetched"\n'
        'cat "$FIXTURE_RESPONSE"\n'
    )
    gh.chmod(0o755)
    env = {**os.environ, "PATH": str(gh.parent) + os.pathsep + os.environ["PATH"],
           "GITHUB_REPOSITORY": "example/project", "PR_NUMBER": "7",
           "GITHUB_EVENT_PATH": str(root / "event.json"), "RUNNER_TEMP": str(root),
           "FAKE_API_MODE": mode, "FIXTURE_RESPONSE": str(response), "FIXTURE_AFTER": str(root / "race.json"),
           "POLICY_SHA": current["base"]["sha"], "GITHUB_RUN_ID": "45", "GITHUB_RUN_ATTEMPT": "2"}
    (root / "race.json").write_text(json.dumps({**current, "body": current["body"] + "changed"}))
    if mode == "invalid-number":
        env["PR_NUMBER"] = "7; touch injected"
    outputs = ""
    for name in ("Fetch current PR", "Fetch PR Git objects", "Validate current PR metadata",
                 "Fetch PR after validation", "Verify snapshot freshness and write proof"):
        step = source.split(f"- name: {name}\n", 1)[1].split("\n      - ", 1)[0]
        command = textwrap.dedent(step.split("run: |\n", 1)[1])
        result = subprocess.run(["bash", "-c", command], cwd=root, env=env, text=True, capture_output=True)
        outputs += result.stdout + result.stderr
        if result.returncode:
            break
    assert (result.returncode == 0) == (mode in {"valid", "injection", "pr-code"}), outputs
    assert not (root / "injected").exists()
    assert "private-response" not in outputs
    assert "private-text" not in outputs
    assert "Traceback" not in outputs


def trusted_pr(current):
    value = copy.deepcopy(current)
    value.update(merged=False, merge_commit_sha=None, commits=1)
    value["base"]["repo"] = {"full_name": "example/project"}
    value["head"]["repo"] = {"full_name": "contributor/fork"}
    return value


def run_trusted(root, event, current, after=None, *, policy=None):
    for name, value in (("event.json", event), ("current-pr.json", current),
                        ("after.json", current if after is None else after)):
        (root / name).write_text(json.dumps(value))
    result_path = root / "trusted-result.json"
    result_path.unlink(missing_ok=True)
    return subprocess.run([
        sys.executable, "-I", str(root / "scripts/validate-pr-metadata.py"), "--event", str(root / "event.json"),
        "--current-pr", str(root / "current-pr.json"), "--current-pr-after", str(root / "after.json"),
        "--trusted-policy-sha", policy or git(root, "rev-parse", "HEAD"),
        "--repository", "example/project", "--result", str(result_path),
    ], cwd=root, text=True, capture_output=True,
        env={**os.environ, "GITHUB_RUN_ID": "45", "GITHUB_RUN_ATTEMPT": "2", "PYTHONPATH": str(root)})


def test_trusted_metadata_uses_policy_checkout_and_redacted_double_snapshot(snapshot):
    root, event, current = snapshot
    current = trusted_pr(current)
    event.update(repository={"full_name": "example/project"}, pull_request=copy.deepcopy(current))
    policy = current["base"]["sha"]
    git(root, "checkout", "-q", "--detach", policy)
    (root / "sitecustomize.py").write_text("from pathlib import Path; Path('injected').touch()")
    event["pull_request"]["body"] = None
    result = run_trusted(root, event, current)
    assert result.returncode == 0, result.stderr
    proof = json.loads((root / "trusted-result.json").read_text())
    assert proof["target_sha"] == current["head"]["sha"]
    assert proof["base_sha"] == policy
    assert proof["policy_sha"] == policy and proof["run_attempt"] == 2
    assert "body" not in proof and "title" not in proof
    assert "private" not in json.dumps(proof)
    assert not (root / "injected").exists()


@pytest.mark.parametrize("complete", [False, True])
def test_trusted_exception_uses_sibling_policy_not_pr_helper_or_cwd(snapshot, complete):
    root, event, current = snapshot
    current = trusted_pr(current)
    policy = current["base"]["sha"]
    # The PR's helper is executable attacker-controlled source, read only as Git objects.
    (root / "scripts/validate-legacy-impact.py").write_text(
        "from pathlib import Path; Path('injected').touch(); raise RuntimeError('private-source')"
    )
    git(root, "add", "scripts/validate-legacy-impact.py")
    git(root, "commit", "-qm", "untrusted PR helper")
    current["head"]["sha"] = git(root, "rev-parse", "HEAD")
    current["commits"] = 2
    declaration = "Classification: `retain-with-exception`"
    if complete:
        declaration += """
- owner: platform
- expiry: 2099-12-31
- reason: supported clients
- compatibility boundary: clients before migration
- removal trigger: migration complete
- risk: bounded compatibility
- validation: focused migration test
- retirement task: F228 T017 #6255
"""
    current["body"] = body(current["head"]["sha"]).replace("Classification: `untouched`", declaration)
    event.update(repository={"full_name": "example/project"}, pull_request=copy.deepcopy(current))
    git(root, "checkout", "-q", "--detach", policy)
    (root / "validate-legacy-impact.py").write_text("raise RuntimeError('private-cwd')")
    result = run_trusted(root, event, current)
    assert result.returncode == (0 if complete else 1), result.stderr
    assert (root / "trusted-result.json").exists() == complete
    assert not (root / "injected").exists()
    assert "private" not in result.stderr and "Traceback" not in result.stderr
    assert git(root, "rev-parse", "HEAD") == policy


def test_open_pr_background_test_merge_is_not_source_identity(snapshot):
    root, event, current = snapshot
    current = trusted_pr(current)
    event.update(repository={"full_name": "example/project"}, pull_request=copy.deepcopy(current))
    current["merge_commit_sha"] = "a" * 40
    after = {**current, "merge_commit_sha": "b" * 40}
    git(root, "checkout", "-q", "--detach", current["base"]["sha"])
    result = run_trusted(root, event, current, after)
    assert result.returncode == 0, result.stderr
    assert json.loads((root / "trusted-result.json").read_text())["merge_commit_sha"] is None


@pytest.mark.parametrize("field", ["body", "title", "head.sha", "base.sha", "base.ref", "base.repo.full_name",
                                  "head.repo.full_name", "state", "merged", "merge_commit_sha", "commits"])
def test_trusted_metadata_rejects_each_changed_snapshot_field(snapshot, field):
    root, event, current = snapshot
    current = trusted_pr(current)
    event.update(repository={"full_name": "example/project"}, pull_request=copy.deepcopy(current))
    after = copy.deepcopy(current)
    parent = after
    *keys, key = field.split(".")
    for name in keys:
        parent = parent[name]
    parent[key] = "changed-private-value"
    git(root, "checkout", "-q", "--detach", current["base"]["sha"])
    result = run_trusted(root, event, current, after)
    assert result.returncode == 1
    assert "changed-private-value" not in result.stderr
    assert not (root / "trusted-result.json").exists()


def test_trusted_metadata_rejects_wrong_repository_policy_and_unmerged_close(snapshot):
    root, event, current = snapshot
    current = trusted_pr(current)
    event.update(repository={"full_name": "example/project"}, pull_request=copy.deepcopy(current))
    policy = current["base"]["sha"]
    assert run_trusted(root, event, current, policy=policy).returncode == 1
    git(root, "checkout", "-q", "--detach", policy)
    event["repository"]["full_name"] = "attacker/project"
    assert run_trusted(root, event, current).returncode == 1
    event["repository"]["full_name"] = "example/project"
    current["state"] = event["pull_request"]["state"] = "closed"
    assert run_trusted(root, event, current).returncode == 1


@pytest.mark.parametrize("kind", ["squash", "rebase", "wrong-parent", "wrong-tree", "merge-commit", "wrong-count"])
def test_merged_metadata_binds_actual_history_not_moving_master(snapshot, kind):
    root, event, current = snapshot
    current = trusted_pr(current)
    base, first = current["base"]["sha"], current["head"]["sha"]
    (root / "specs/211-example/spec.md").write_text("second source change\n")
    git(root, "add", ".")
    git(root, "commit", "-qm", "second source commit")
    head = git(root, "rev-parse", "HEAD")
    tree = git(root, "rev-parse", f"{head}^{{tree}}")
    parent = base
    if kind == "rebase":
        parent = git(root, "commit-tree", f"{first}^{{tree}}", "-p", base, "-m", "rebased first")
    elif kind == "wrong-parent":
        parent = git(root, "commit-tree", f"{base}^{{tree}}", "-m", "unrelated root")
    elif kind == "wrong-tree":
        tree = git(root, "rev-parse", f"{base}^{{tree}}")
    parents = ["-p", parent, "-p", head] if kind == "merge-commit" else ["-p", parent]
    merge = git(root, "commit-tree", tree, *parents, "-m", "merged")
    moved = git(root, "commit-tree", tree, "-p", merge, "-m", "later master")
    api_base = base if kind == "merge-commit" else moved
    current.update(state="closed", merged=True, merge_commit_sha=merge, commits=1 if kind == "wrong-count" else 2)
    current["head"]["sha"] = head
    current["base"]["sha"] = api_base
    current["body"] = body(head)
    event.update(repository={"full_name": "example/project"}, pull_request=copy.deepcopy(current))
    git(root, "checkout", "-q", "--detach", base)
    result = run_trusted(root, event, current)
    assert (result.returncode == 0) == (kind in {"squash", "rebase", "merge-commit"}), result.stderr
    if result.returncode == 0:
        proof = json.loads((root / "trusted-result.json").read_text())
        assert proof["base_sha"] == base
        assert proof["api_base_sha"] == api_base


@pytest.mark.parametrize("followups", [0, 1, 2])
@pytest.mark.parametrize("mutation", [None, "wrong-tree", "wrong-count", "wrong-parent"])
def test_squash_accepts_pr_that_merged_an_updated_master(snapshot, followups, mutation):
    root, event, current = snapshot
    current = trusted_pr(current)
    base, first = current["base"]["sha"], current["head"]["sha"]
    git(root, "checkout", "-q", "--detach", base)
    (root / "other.txt").write_text("new master content\n")
    git(root, "add", "other.txt")
    git(root, "commit", "-qm", "master update")
    checked_base = git(root, "rev-parse", "HEAD")
    git(root, "checkout", "-q", "--detach", first)
    git(root, "merge", "--no-ff", "-qm", "update PR from master", checked_base)
    for index in range(followups):
        (root / "follow-up.txt").write_text(f"source follow-up {index}\n")
        git(root, "add", "follow-up.txt")
        git(root, "commit", "-qm", "source follow-up")
    head = git(root, "rev-parse", "HEAD")
    count = int(git(root, "rev-list", "--count", f"{checked_base}..{head}"))
    tree = git(root, "rev-parse", f"{head}^{{tree}}")
    if mutation == "wrong-tree":
        tree = git(root, "rev-parse", f"{checked_base}^{{tree}}")
    parent = base if mutation == "wrong-parent" else checked_base
    merge = git(root, "commit-tree", tree, "-p", parent, "-m", "squashed PR")
    if mutation == "wrong-count":
        count += 1
    current.update(state="closed", merged=True, merge_commit_sha=merge, commits=count)
    current["head"]["sha"] = head
    current["base"]["sha"] = git(root, "commit-tree", tree, "-p", merge, "-m", "later master")
    current["body"] = body(head)
    event.update(repository={"full_name": "example/project"}, pull_request=copy.deepcopy(current))
    git(root, "checkout", "-q", "--detach", base)
    before = (git(root, "rev-parse", "HEAD"), git(root, "for-each-ref"), (root / ".git/index").read_bytes())
    result = run_trusted(root, event, current)
    assert (result.returncode == 0) == (mutation is None), result.stderr
    if mutation is None:
        assert json.loads((root / "trusted-result.json").read_text())["base_sha"] == checked_base
    else:
        assert not (root / "trusted-result.json").exists()
    assert before == (git(root, "rev-parse", "HEAD"), git(root, "for-each-ref"), (root / ".git/index").read_bytes())


@pytest.fixture
def synced_rebase(snapshot):
    root, event, original = snapshot
    current = trusted_pr(original)
    base, first = current["base"]["sha"], current["head"]["sha"]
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
    assert git(root, "rev-parse", f"{head}^{{tree}}") == git(root, "rev-parse", "HEAD^{tree}")
    current.update(state="closed", merged=True, merge_commit_sha=targets[-1], commits=4)
    current["head"]["sha"] = head
    current["base"]["sha"] = checked
    current["body"] = body(head)
    git(root, "checkout", "-q", "--detach", base)
    return root, event, current, base, checked, sources, targets


@pytest.mark.parametrize("advanced_api_base", [False, True])
def test_rebase_accepts_terminal_target_sync_without_mutating_checkout(synced_rebase, advanced_api_base):
    root, event, current, base, checked, _, targets = synced_rebase
    if advanced_api_base:
        current["base"]["sha"] = git(
            root, "commit-tree", f"{targets[-1]}^{{tree}}", "-p", targets[-1], "-m", "later master",
        )
    event.update(repository={"full_name": "example/project"}, pull_request=copy.deepcopy(current))
    before = (
        git(root, "rev-parse", "HEAD"), git(root, "for-each-ref"),
        (root / ".git/index").read_bytes(), (root / "scripts/validate-pr-metadata.py").read_bytes(),
    )
    result = run_trusted(root, event, current)
    assert result.returncode == 0, result.stderr
    assert json.loads((root / "trusted-result.json").read_text())["base_sha"] == checked
    assert before == (
        git(root, "rev-parse", "HEAD"), git(root, "for-each-ref"),
        (root / ".git/index").read_bytes(), (root / "scripts/validate-pr-metadata.py").read_bytes(),
    )
    assert git(root, "diff", "--stat") == git(root, "diff", "--cached", "--stat") == ""
    assert git(root, "rev-parse", "HEAD") == base


@pytest.mark.parametrize("mutation", [
    "wrong-count", "wrong-base", "dropped", "extra", "reordered", "intermediate",
    "final-tree", "manual-sync", "extra-source-merge", "octopus", "missing-head",
    "sync-conflict", "retained-extra", "dropped-extra", "extra-extra",
])
def test_rebase_terminal_sync_rejects_unproven_history(synced_rebase, mutation):
    root, event, current, base, checked, sources, targets = synced_rebase
    head = current["head"]["sha"]
    trees = [git(root, "rev-parse", f"{sha}^{{tree}}") for sha in targets]
    parent = checked
    if mutation == "wrong-count":
        current["commits"] += 1
    elif mutation == "wrong-base":
        parent = base
    elif mutation == "dropped":
        trees = trees[1:]
    elif mutation == "extra":
        trees.append(trees[-1])
    elif mutation == "reordered":
        trees[0], trees[1] = trees[1], trees[0]
    elif mutation == "intermediate":
        trees[0] = git(root, "rev-parse", f"{checked}^{{tree}}")
    elif mutation == "final-tree":
        trees[-1] = git(root, "rev-parse", f"{checked}^{{tree}}")
    elif mutation in {"retained-extra", "dropped-extra", "extra-extra"}:
        for index, target in enumerate(targets):
            git(root, "checkout", "-q", "--detach", target)
            (root / "unreviewed.txt").write_text("unreviewed addition\n")
            git(root, "add", "unreviewed.txt")
            trees[index] = git(root, "write-tree")
            git(root, "commit", "-qm", "fixture extra")
        if mutation == "dropped-extra":
            trees = trees[1:]
        elif mutation == "extra-extra":
            trees.append(trees[-1])
    elif mutation == "manual-sync":
        git(root, "checkout", "-q", "--detach", head)
        (root / "unreviewed.txt").write_text("extra sync content\n")
        git(root, "add", "unreviewed.txt")
        tree = git(root, "write-tree")
        head = git(root, "commit-tree", tree, "-p", sources[-1], "-p", checked, "-m", "edited sync")
        trees[-1] = tree  # Even an identical final tree must not hide a bad sync.
    elif mutation == "extra-source-merge":
        side = git(root, "commit-tree", f"{base}^{{tree}}", "-p", base, "-m", "side")
        source_merge = git(
            root, "commit-tree", f"{sources[-1]}^{{tree}}",
            "-p", sources[-1], "-p", side, "-m", "extra source merge",
        )
        head = git(root, "commit-tree", trees[-1], "-p", source_merge, "-p", checked, "-m", "sync")
        current["commits"] = int(git(root, "rev-list", "--count", f"{checked}..{head}"))
    elif mutation == "octopus":
        side = git(root, "commit-tree", f"{base}^{{tree}}", "-m", "unrelated")
        head = git(
            root, "commit-tree", trees[-1], "-p", sources[-1],
            "-p", checked, "-p", side, "-m", "octopus",
        )
        current["commits"] = int(git(root, "rev-list", "--count", f"{checked}..{head}"))
    elif mutation == "missing-head":
        head = "f" * 40
    elif mutation == "sync-conflict":
        git(root, "checkout", "-q", "--detach", checked)
        path = root / "specs/211-example/spec.md"
        path.parent.mkdir(parents=True)
        path.write_text("target's conflicting version\n")
        git(root, "add", ".")
        git(root, "commit", "-qm", "conflicting target")
        parent = checked = git(root, "rev-parse", "HEAD")
        conflict = subprocess.run(
            ["git", "merge-tree", "--write-tree", sources[-1], checked],
            cwd=root, text=True, capture_output=True,
        )
        assert conflict.returncode == 1, conflict.stdout
        head = git(root, "commit-tree", trees[-1], "-p", sources[-1], "-p", checked, "-m", "resolved sync")
        current["base"]["sha"] = checked
    for tree in trees:
        parent = git(root, "commit-tree", tree, "-p", parent, "-m", "replayed")
    current.update(merge_commit_sha=parent)
    current["head"]["sha"] = head
    current["body"] = body(head)
    event.update(repository={"full_name": "example/project"}, pull_request=copy.deepcopy(current))
    git(root, "checkout", "-q", "--detach", base)
    result = run_trusted(root, event, current)
    assert result.returncode == 1, result.stdout
    assert not (root / "trusted-result.json").exists()


def test_squash_of_synced_source_rejects_unprovable_target_advance(synced_rebase):
    root, event, current, base, checked, _, _ = synced_rebase
    # Its length is not proof of a squash rather than tampered replay.
    git(root, "checkout", "-q", "--detach", checked)
    (root / "later-target.txt").write_text("separate target change\n")
    git(root, "add", "later-target.txt")
    git(root, "commit", "-qm", "later target change")
    advanced = git(root, "rev-parse", "HEAD")
    tree = git(root, "merge-tree", "--write-tree", advanced, current["head"]["sha"])
    current["merge_commit_sha"] = git(root, "commit-tree", tree, "-p", advanced, "-m", "squash")
    event.update(repository={"full_name": "example/project"}, pull_request=copy.deepcopy(current))
    git(root, "checkout", "-q", "--detach", base)
    result = run_trusted(root, event, current)
    assert result.returncode == 1, result.stdout
    assert not (root / "trusted-result.json").exists()


def test_merge_accepts_pr_head_that_merged_the_checked_base(snapshot):
    root, event, current = snapshot
    current = trusted_pr(current)
    base, first = current["base"]["sha"], current["head"]["sha"]

    git(root, "checkout", "-q", "--detach", base)
    (root / "other.txt").write_text("target update\n")
    git(root, "add", "other.txt")
    git(root, "commit", "-qm", "target update")
    checked_base = git(root, "rev-parse", "HEAD")

    git(root, "checkout", "-q", "--detach", first)
    git(root, "merge", "--no-ff", "-qm", "merge target into PR", checked_base)
    (root / "follow-up.txt").write_text("follow-up source fix\n")
    git(root, "add", "follow-up.txt")
    git(root, "commit", "-qm", "follow-up source fix")
    head = git(root, "rev-parse", "HEAD")
    count = int(git(root, "rev-list", "--count", f"{checked_base}..{head}"))
    tree = git(root, "rev-parse", f"{head}^{{tree}}")
    merge = git(root, "commit-tree", tree, "-p", checked_base, "-p", head, "-m", "merge PR")

    current.update(state="closed", merged=True, merge_commit_sha=merge, commits=count)
    current["head"]["sha"] = head
    current["base"]["sha"] = merge
    current["body"] = body(head)
    event.update(repository={"full_name": "example/project"}, pull_request=copy.deepcopy(current))
    git(root, "checkout", "-q", "--detach", base)

    result = run_trusted(root, event, current)
    assert result.returncode == 0, result.stderr
    assert json.loads((root / "trusted-result.json").read_text())["base_sha"] == checked_base


def test_squash_accepts_target_advanced_after_pr_branch_was_cut(snapshot):
    root, event, current = snapshot
    current = trusted_pr(current)
    base, first = current["base"]["sha"], current["head"]["sha"]

    git(root, "checkout", "-q", "--detach", base)
    (root / "master-only.txt").write_text("target advanced\n")
    git(root, "add", "master-only.txt")
    git(root, "commit", "-qm", "target branch update")
    target = git(root, "rev-parse", "HEAD")

    git(root, "checkout", "-q", "--detach", first)
    (root / "specs/211-example/source-only.txt").write_text("reviewed source\n")
    git(root, "add", ".")
    git(root, "commit", "-qm", "second source commit")
    head = git(root, "rev-parse", "HEAD")
    count = int(git(root, "rev-list", "--count", f"{base}..{head}"))
    tree = git(root, "merge-tree", "--write-tree", target, head)
    merge = git(root, "commit-tree", tree, "-p", target, "-m", "squashed PR")

    current.update(state="closed", merged=True, merge_commit_sha=merge, commits=count)
    current["head"]["sha"] = head
    current["body"] = body(head)
    event.update(repository={"full_name": "example/project"}, pull_request=copy.deepcopy(current))
    git(root, "checkout", "-q", "--detach", base)

    result = run_trusted(root, event, current)
    assert result.returncode == 0, result.stderr
    assert json.loads((root / "trusted-result.json").read_text())["base_sha"] == base


def test_squash_rejects_edited_tree_when_target_advanced(snapshot):
    root, event, current = snapshot
    current = trusted_pr(current)
    base, first = current["base"]["sha"], current["head"]["sha"]

    git(root, "checkout", "-q", "--detach", base)
    (root / "master-only.txt").write_text("target advanced\n")
    git(root, "add", "master-only.txt")
    git(root, "commit", "-qm", "target branch update")
    target = git(root, "rev-parse", "HEAD")

    git(root, "checkout", "-q", "--detach", first)
    (root / "specs/211-example/source-only.txt").write_text("reviewed source\n")
    git(root, "add", ".")
    git(root, "commit", "-qm", "second source commit")
    head = git(root, "rev-parse", "HEAD")
    count = int(git(root, "rev-list", "--count", f"{base}..{head}"))
    merge = git(root, "commit-tree", f"{target}^{{tree}}", "-p", target, "-m", "edited squash")

    current.update(state="closed", merged=True, merge_commit_sha=merge, commits=count)
    current["head"]["sha"] = head
    current["body"] = body(head)
    event.update(repository={"full_name": "example/project"}, pull_request=copy.deepcopy(current))
    git(root, "checkout", "-q", "--detach", base)

    result = run_trusted(root, event, current)
    assert result.returncode == 1



def replay_history(snapshot, *, advance=True):
    root, event, original = snapshot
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
    current["body"] = body(sources[-1])
    current["base"]["sha"] = git(root, "commit-tree", "HEAD^{tree}", "-p", targets[-1], "-m", "later master")
    event.update(repository={"full_name": "example/project"}, pull_request=copy.deepcopy(current))
    git(root, "checkout", "-q", "--detach", base)
    return root, event, current, base, target_start, sources, targets


@pytest.mark.parametrize("advance", [False, True])
def test_linear_replay_proves_each_tree_without_changing_checkout(snapshot, advance):
    root, event, current, base, _, _, _ = replay_history(snapshot, advance=advance)
    before = (git(root, "rev-parse", "HEAD"), git(root, "for-each-ref"),
              (root / ".git/index").read_bytes(), (root / "scripts/validate-pr-metadata.py").read_bytes())
    result = run_trusted(root, event, current)
    assert result.returncode == 0, result.stderr
    assert json.loads((root / "trusted-result.json").read_text())["base_sha"] == base
    assert before == (git(root, "rev-parse", "HEAD"), git(root, "for-each-ref"),
                      (root / ".git/index").read_bytes(), (root / "scripts/validate-pr-metadata.py").read_bytes())


@pytest.mark.parametrize("mutation", [
    "count", "dropped", "extra", "order", "intermediate", "final", "source-merge",
    "target-merge", "unrelated", "missing-head", "missing-merge", "conflict",
])
@pytest.mark.parametrize("advance", [False, True])
def test_linear_replay_rejects_unproved_histories(snapshot, mutation, advance):
    root, event, current, base, start, sources, targets = replay_history(snapshot, advance=advance)
    trees = [git(root, "rev-parse", f"{sha}^{{tree}}") for sha in targets]
    parent = start
    if mutation == "count":
        current["commits"] += 1
    elif mutation == "dropped":
        trees = trees[1:]
    elif mutation == "extra":
        trees.append(trees[-1])
    elif mutation == "order":
        trees[0], trees[1] = trees[1], trees[0]
    elif mutation == "intermediate":
        trees[0] = git(root, "rev-parse", f"{start}^{{tree}}")
    elif mutation == "final":
        trees[-1] = git(root, "rev-parse", f"{start}^{{tree}}")
    elif mutation == "source-merge":
        current["head"]["sha"] = git(root, "commit-tree", f"{sources[-1]}^{{tree}}",
                                     "-p", sources[-1], "-p", start, "-m", "unproved source merge")
    elif mutation == "target-merge":
        parent = git(root, "commit-tree", trees[0], "-p", start, "-p", sources[0], "-m", "target merge")
        trees = trees[1:]
    elif mutation == "unrelated":
        parent = git(root, "commit-tree", f"{start}^{{tree}}", "-m", "unrelated root")
    elif mutation == "missing-head":
        current["head"]["sha"] = "f" * 40
    elif mutation == "conflict":
        git(root, "checkout", "-q", "--detach", start)
        path = root / "specs/211-example/spec.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("conflicting target content\n")
        git(root, "add", "specs/211-example/spec.md")
        git(root, "commit", "-qm", "conflicting target")
        parent = git(root, "rev-parse", "HEAD")
    for tree in trees:
        parent = git(root, "commit-tree", tree, "-p", parent, "-m", "replayed")
    current["merge_commit_sha"] = "f" * 40 if mutation == "missing-merge" else parent
    current["body"] = body(current["head"]["sha"])
    event["pull_request"] = copy.deepcopy(current)
    git(root, "checkout", "-q", "--detach", base)
    result = run_trusted(root, event, current)
    assert result.returncode == 1, result.stdout
    assert not (root / "trusted-result.json").exists()


@pytest.mark.parametrize("overlap", [None, "same", "transient", "rename", "directory", "source-transient", "whitespace"])
def test_squash_requires_all_intermediate_paths_to_be_independent(snapshot, overlap):
    root, event, original = snapshot
    current = trusted_pr(original)
    base = current["base"]["sha"]
    (root / "specs/211-example/source-only.txt").write_text("source-only\n")
    unusual_path = " \nsource\t "
    if overlap == "whitespace":
        (root / unusual_path).write_text("reviewed unusual name\n")
        git(root, "add", unusual_path)
    git(root, "add", "specs/211-example/source-only.txt")
    git(root, "commit", "-qm", "second source")
    if overlap == "source-transient":
        (root / "transient.txt").write_text("source transient\n")
        git(root, "add", "transient.txt")
        git(root, "commit", "-qm", "source transient add")
        git(root, "rm", "transient.txt")
        git(root, "commit", "-qm", "source transient remove")
    head = git(root, "rev-parse", "HEAD")
    count = int(git(root, "rev-list", "--count", f"{base}..{head}"))
    git(root, "checkout", "-q", "--detach", base)
    if overlap:
        name = unusual_path if overlap == "whitespace" else "specs" if overlap == "directory" else (
            "transient.txt" if overlap == "source-transient" else "specs/211-example/spec.md")
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("example\n" if overlap == "same" else "transient target\n")
        git(root, "add", name)
        git(root, "commit", "-qm", "target overlap")
        if overlap in {"transient", "rename", "directory", "whitespace"}:
            if overlap == "rename":
                git(root, "mv", name, "renamed.txt")
            else:
                git(root, "rm", name)
            git(root, "commit", "-qm", "target removes overlap")
    # End the prefix with independent changes; a net-diff-only check would
    # miss the earlier transient paths and a final-tree shortcut would pass.
    for index in range(2):
        (root / "target-only.txt").write_text(f"independent revision {index}\n")
        git(root, "add", "target-only.txt")
        git(root, "commit", "-qm", "independent target update")
    parent = git(root, "rev-parse", "HEAD")
    tree = git(root, "merge-tree", "--write-tree", f"--merge-base={base}", parent, head)
    merge = git(root, "commit-tree", tree, "-p", parent, "-m", "squash or ambiguous replay")
    current.update(state="closed", merged=True, commits=count, merge_commit_sha=merge)
    current["head"]["sha"], current["body"] = head, body(head)
    event.update(repository={"full_name": "example/project"}, pull_request=copy.deepcopy(current))
    git(root, "checkout", "-q", "--detach", base)
    result = run_trusted(root, event, current)
    assert (result.returncode == 0) == (overlap is None), result.stderr
    if result.returncode == 0:
        assert json.loads((root / "trusted-result.json").read_text())["base_sha"] == base
