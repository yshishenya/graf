from __future__ import annotations

import copy
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from test_pr_metadata_event import git, snapshot as snapshot


ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/ci-pr-scope.py"


def load_scope():
    spec = importlib.util.spec_from_file_location("ci_pr_scope", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_only_known_text_edit_shape_can_skip_code():
    scope = load_scope()
    for changes in ({"body": {"from": "old"}}, {"title": {"from": "old"}, "body": {"from": None}}):
        event = {"action": "edited", "changes": changes}
        assert scope.text_only(event)
        assert not scope.text_only({**event, "action": "synchronize"})
    for changes in ({}, None, [], {"base": {"ref": {"from": "other"}}},
                    {"body": {}}, {"body": {"from": 7}}, {"body": {"from": "x", "extra": 1}},
                    {"body": {"from": "x"}, "unknown": {}}):
        assert not scope.text_only({"action": "edited", "changes": changes})


def test_native_scope_uses_exact_git_diff_and_both_rename_sides(tmp_path):
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=tmp_path, text=True).strip()

    git("init", "-q")
    git("config", "user.name", "Scope Contract")
    git("config", "user.email", "scope@example.test")
    source = tmp_path / "apps/macos/old.swift"
    source.parent.mkdir(parents=True)
    source.write_text("unchanged contents\n")
    git("add", ".")
    git("commit", "-qm", "base")
    base = git("rev-parse", "HEAD")
    source.rename(tmp_path / "notes.md")
    git("add", ".")
    git("commit", "-qm", "rename native to documentation")
    head = git("rev-parse", "HEAD")
    event = {"number": 7, "action": "synchronize", "pull_request": {
        "number": 7, "head": {"sha": head}, "base": {"sha": base}}}

    def run(value):
        path = tmp_path / "event.json"
        path.write_text(json.dumps(value))
        return subprocess.run([sys.executable, str(SCRIPT), str(path), "--event-name", "pull_request"],
                              cwd=tmp_path, text=True, capture_output=True)

    for default in (base, head):
        git("update-ref", "refs/remotes/origin/master", default)
        result = run(event)
        assert result.returncode == 0, result.stderr
        value = json.loads(result.stdout)
        assert value["native_required"] is True
        assert value["base_sha"] == base and value["target_sha"] == head
    bad = copy.deepcopy(event)
    bad["pull_request"]["base"]["sha"] = "f" * 40
    assert run(bad).returncode != 0


def test_native_scope_fails_conservatively_for_shared_and_unknown_paths():
    scope = load_scope()
    for path in ("apps/macos/foo.swift", "apps/server/src/twobrain_rec_server/api/v1/users.py",
                 "apps/server/src/twobrain_rec_server/outcomes/meeting_minutes.md", "apps/macos/Resources/prompt.md",
                 "apps/server/src/twobrain_rec_server/cabinet/routes.py", "scripts/check_notification_retirement.py",
                 "infra/scripts/dev-harness.sh", "scripts/../apps/macos/x.swift", "scripts-new/tool.py", "new-system/config",
                 ".github/workflows/governance-fast.yml", "docs/fake.md\napps/macos/source.swift"):
        assert scope.native_required([path]), path
    for path in ("docs/release.md", "specs/211-example/tasks.md", "changes/unreleased/F211.yaml",
                 "apps/server/tests/unit/test_billing.py", "apps/server/src/twobrain_rec_server/billing/usage.py",
                 "scripts/ship.py", "infra/scripts/cd-remote.sh", "tests/governance/test_release_sha_proof.py"):
        assert not scope.native_required([path]), path
    assert scope.native_required([])
    # one native path among tooling paths still runs the native job
    assert scope.native_required(["scripts/ship.py", "apps/macos/Package.swift"])


def test_tooling_that_the_native_build_reads_is_never_called_independent():
    """The desktop sources and scripts may read only the tooling files that keep the native job on."""
    import re

    scope = load_scope()
    reference = re.compile(r"(?<![A-Za-z0-9_/.-])((?:infra/scripts|scripts|tests/governance)/[A-Za-z0-9_./-]*[A-Za-z0-9_])")
    found = set()
    for path in (ROOT / "apps/macos").rglob("*"):
        if not path.is_file() or path.suffix not in {".swift", ".sh", ".json", ".md"} or "/.build/" in str(path):
            continue
        for match in reference.findall(path.read_text(encoding="utf-8", errors="ignore")):
            found.add(match)
    assert scope.TOOLING_READ_BY_NATIVE <= found, "the exception list names files the native sources no longer read"
    for name in sorted(found):
        if (ROOT / name).is_file():
            assert scope.native_required([name]), f"{name} is read by the native sources but would skip the native job"


@pytest.mark.parametrize(("scope_result", "required", "native_result", "code"), [
    ("success", "false", "skipped", 0), ("success", "true", "success", 0),
    ("failure", "false", "skipped", 1), ("success", "true", "skipped", 1),
    ("success", "true", "cancelled", 1), ("success", "", "skipped", 1),
])
def test_actual_native_terminal_shell_rejects_missing_execution(scope_result, required, native_result, code):
    import yaml

    workflow = yaml.safe_load((ROOT / ".github/workflows/macos-pr.yml").read_text())
    final = workflow["jobs"]["result"]
    assert final["name"] == 'macos-pr'
    command = final["steps"][0]["run"]
    result = subprocess.run(["bash", "-c", command], text=True, capture_output=True,
                            env={**os.environ, "SCOPE_RESULT": scope_result,
                                 "NATIVE_REQUIRED": required, "NATIVE_RESULT": native_result,
                                 "TEXT_ONLY": "false", "NATIVE_ATTEMPT": "1", "GITHUB_RUN_ATTEMPT": "1"})
    assert result.returncode == code, result.stdout + result.stderr


@pytest.mark.parametrize("attempt", ["", "1", "2"])
def test_gate_only_retry_requires_current_swift_success(attempt):
    import yaml

    jobs = yaml.safe_load((ROOT / ".github/workflows/macos-pr.yml").read_text())["jobs"]
    gate = jobs["result"]["steps"][0]
    env = {**os.environ, "SCOPE_RESULT": "success", "NATIVE_REQUIRED": "true", "TEXT_ONLY": "false",
           "NATIVE_RESULT": "success", "GITHUB_RUN_ATTEMPT": "2", "NATIVE_ATTEMPT": attempt}
    result = subprocess.run(["bash", "-c", gate["run"]], env=env)
    assert (result.returncode == 0) == (attempt == "2")
    assert gate["env"]["NATIVE_ATTEMPT"] == "${{ needs.native.outputs.attempt }}"
    assert jobs["native"]["outputs"]["attempt"] == "${{ steps.validate.outputs.attempt }}"
    build = next(step["run"] for step in jobs["native"]["steps"] if step.get("id") == "validate")
    assert build.index("ContractValidation") < build.index('echo "attempt=$GITHUB_RUN_ATTEMPT"')


@pytest.mark.parametrize("attempt,required", [(2, True), (3, False)])
def test_inherited_native_scope_is_recomputed_for_current_attempt(snapshot, attempt, required):
    import yaml
    from test_pr_checks import checks

    root, event, pr = snapshot
    if required:
        (root / "App.swift").write_text("// native change")
        git(root, "add", "App.swift")
        git(root, "commit", "-qm", "native")
        pr["head"]["sha"] = git(root, "rev-parse", "HEAD")
    event.update(action="synchronize", pull_request=pr)
    (root / "event.json").write_text(json.dumps(event))
    (root / ".ci-tools").symlink_to(ROOT, target_is_directory=True)
    jobs = yaml.safe_load((ROOT / ".github/workflows/macos-pr.yml").read_text())["jobs"]
    scope = jobs["scope"]
    output = root / "output"
    env = {**os.environ, "GITHUB_EVENT_PATH": str(root / "event.json"), "RUNNER_TEMP": str(root),
           "GITHUB_OUTPUT": str(output), "GITHUB_REPOSITORY": "owner/repo", "GITHUB_RUN_ID": "25",
           "GITHUB_RUN_ATTEMPT": "1"}
    resolve = next(step for step in scope["steps"] if step.get("id") == "scope")
    subprocess.run(["bash", "-c", resolve["run"]], cwd=root, env=env, check=True)
    values = dict(line.split("=", 1) for line in output.read_text().splitlines())
    path = root / "native-scope.json"
    original = json.loads(path.read_text())
    assert values["attempt"] == "1" and json.loads(values["proof"]) == original
    assert original["native_required"] is required
    steps = jobs["result"]["steps"]
    retry, upload = steps[-3:-1]
    assert retry["if"] == upload["if"] == "needs.scope.outputs.attempt != github.run_attempt"
    assert upload["uses"] == scope["steps"][-1]["uses"]
    assert upload["with"] == scope["steps"][-1]["with"]
    assert upload["with"]["name"] == "graf-native-scope-${{ github.run_id }}-${{ github.run_attempt }}"
    assert retry["env"]["PREVIOUS_SCOPE"] == "${{ needs.scope.outputs.proof }}"
    env.update(GITHUB_RUN_ATTEMPT=str(attempt), SCOPE_ATTEMPT=values["attempt"],
               NATIVE_REQUIRED=values["native_required"], TEXT_ONLY=values["text_only"])

    def recompute(previous):
        path.unlink(missing_ok=True)
        return subprocess.run(["bash", "-c", retry["run"]], cwd=root,
                              env={**env, "PREVIOUS_SCOPE": json.dumps(previous)}).returncode

    assert recompute(original) == 0
    current = json.loads(path.read_text())
    assert current == dict(original, run_attempt=attempt)
    run = dict(id=25, run_attempt=attempt, name="macos-pr", path=".github/workflows/macos-pr.yml",
               event="pull_request", head_sha=pr["head"]["sha"], repository={"full_name": "owner/repo"},
               status="completed", conclusion="success", jobs=[
                   dict(name="Determine native scope", conclusion="success"),
                   dict(name="Swift build and tests", conclusion="success" if required else "skipped"),
                   dict(name="macos-pr", conclusion="success")])
    checks.validate_source(pr, "owner/repo", pr["base"]["sha"], "macos-pr", run, current)
    for change in ({"run_attempt": 0}, {"run_attempt": attempt}, {"paths_digest": "f" * 64},
                   {"base_sha": "f" * 40}, {"run_id": 26}, {"native_required": not required}):
        assert recompute({**original, **change}) != 0
    env["NATIVE_REQUIRED"] = str(not required).lower()
    assert recompute(original) != 0


@pytest.mark.parametrize('reuse_status', [0, 1])
def test_actual_native_text_terminal_runs_verifier_instead_of_unconditional_pass(tmp_path, reuse_status):
    import yaml
    final = yaml.safe_load((ROOT / '.github/workflows/macos-pr.yml').read_text())['jobs']['result']
    assert final['name'] == 'macos-pr'
    tools = next(step for step in final['steps'] if step.get('name') == 'Checkout current workflow tools')
    assert tools['if'] == "needs.scope.outputs.text_only == 'true' || needs.scope.outputs.attempt != github.run_attempt"
    assert final['steps'][1]['if'] == tools['if']
    assert tools['with']['ref'] == '${{ github.workflow_sha }}'
    assert tools['with']['path'] == '.ci-tools'
    reuse = [step for step in final['steps'] if '--reuse-component' in step.get('run', '')]
    assert len(reuse) == 1
    assert reuse[0]['if'] == "needs.scope.outputs.text_only == 'true'"
    marker = tmp_path / 'called'
    shim = tmp_path / 'python3'
    shim.write_text('#!/bin/sh\nprintf "%s\\n" "$*" > "$REUSE_CALL"\nexit "$REUSE_STATUS"\n')
    shim.chmod(0o755)
    result = subprocess.run(['bash', '-c', reuse[0]['run']], capture_output=True, text=True,
                            env={**os.environ, 'PATH':str(tmp_path)+os.pathsep+os.environ['PATH'],
                                 'REUSE_CALL':str(marker), 'REUSE_STATUS':str(reuse_status),
                                 'GITHUB_REPOSITORY':'owner/repo', 'GITHUB_EVENT_PATH':'event.json',
                                 'GITHUB_RUN_ID':'25', 'GITHUB_RUN_ATTEMPT':'1'})
    assert result.returncode == reuse_status
    assert '--reuse-component macos-pr' in marker.read_text()
    assert '-I .ci-tools/scripts/validate-pr-checks.py' in marker.read_text()


@pytest.mark.parametrize('workflow', ['governance-fast', 'macos-pr'])
def test_actual_scope_uses_current_tools_with_historical_merged_head(snapshot, monkeypatch, workflow):
    import yaml

    root, event, pr = snapshot
    head, base = pr['head']['sha'], pr['base']['sha']
    merge = git(root, 'commit-tree', head + '^{tree}', '-p', base, '-m', 'squashed PR')
    git(root, 'checkout', '--detach', merge)
    for name in ('ci-pr-scope.py', 'ci-event-identity.py', 'validate-pr-metadata.py',
                 'validate-pr-checks.py', 'validate-ci-receipt.py',
                 'validate-changelog-fragments.py'):
        shutil.copy2(ROOT / 'scripts' / name, root / 'scripts' / name)
    (root / '.github').mkdir()
    shutil.copy2(ROOT / '.github/pr-check-policy.json', root / '.github/pr-check-policy.json')
    git(root, 'add', 'scripts', '.github')
    git(root, 'commit', '-qm', 'current workflow tools after older PR merge')
    workflow_sha = git(root, 'rev-parse', 'HEAD')
    pr.update(merged=True, state='closed', merge_commit_sha=merge, commits=1)
    pr['base']['sha'] = workflow_sha
    event.update(action='edited', changes={'body': {'from': 'old'}}, pull_request=pr)
    git(root, 'checkout', '--detach', head)
    assert not (root / 'scripts/ci-pr-scope.py').exists()
    assert not (root / 'scripts/validate-pr-checks.py').exists()

    steps = yaml.load((ROOT / f'.github/workflows/{workflow}.yml').read_text(), Loader=yaml.BaseLoader)['jobs']['scope']['steps']
    checkout = next(step for step in steps if step.get('name') == 'Checkout current workflow tools')
    config = checkout['with']
    assert config['ref'] == '${{ github.workflow_sha }}'
    assert config['persist-credentials'] == 'false'
    assert config['sparse-checkout-cone-mode'] == 'false'
    # Execute the configured sparse checkout with real Git, retaining the old primary HEAD.
    tools = root / config['path']
    git(root, 'clone', '--quiet', '--no-checkout', str(root), str(tools))
    git(tools, 'sparse-checkout', 'set', '--no-cone', *config['sparse-checkout'].splitlines())
    git(tools, 'checkout', '--quiet', workflow_sha)
    event_path = root / 'event.json'
    event_path.write_text(json.dumps(event))
    output = root / 'outputs'
    command = next(step['run'] for step in steps if step.get('id') == 'scope')
    environment = {**os.environ, 'GITHUB_EVENT_PATH': str(event_path), 'EVENT_NAME': 'pull_request',
                   'RUNNER_TEMP': str(root), 'GITHUB_OUTPUT': str(output),
                   'GITHUB_REPOSITORY': 'owner/repo', 'GITHUB_RUN_ID': '25', 'GITHUB_RUN_ATTEMPT': '1'}
    result = subprocess.run(['bash', '-c', command], cwd=root, text=True, capture_output=True, env=environment)
    assert result.returncode == 0, result.stderr
    proof_path = root / ('code-scope.json' if workflow == 'governance-fast' else 'native-scope.json')
    proof = json.loads(proof_path.read_text())
    assert proof['text_only'] is True and 'text_only=true' in output.read_text()
    assert proof['base_sha'] == base != workflow_sha
    assert proof['target_sha'] == git(root, 'rev-parse', 'HEAD') == head
    # The real verifier also loads siblings and policy from the tools checkout,
    # while its Git reader must still inspect the historical primary checkout.
    monkeypatch.chdir(root)
    spec = importlib.util.spec_from_file_location('current_pr_checks', tools / 'scripts/validate-pr-checks.py')
    verifier = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(verifier)
    assert verifier.ROOT == tools
    assert verifier.metadata.checked_base(pr) == base
    assert verifier.module('ci-pr-scope').resolve(event, 'pull_request') == {
        key: value for key, value in proof.items() if key not in {'repository', 'run_id', 'run_attempt'}
    }
    assert json.loads((verifier.ROOT / '.github/pr-check-policy.json').read_text()) == json.loads(
        (ROOT / '.github/pr-check-policy.json').read_text())
    git(root, 'checkout', '--detach', workflow_sha)
    proof_path.unlink()
    rejected = subprocess.run(['bash', '-c', command], cwd=root, text=True, capture_output=True, env=environment)
    assert rejected.returncode != 0 and not proof_path.exists()
