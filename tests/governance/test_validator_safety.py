from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[2]


def load_script(name: str):
    path = ROOT / "scripts" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def load_harness_validators():
    path = ROOT / "harness" / "src" / "dev_harness" / "validators.py"
    spec = importlib.util.spec_from_file_location("harness_validators", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_legacy_validator_rejects_invalid_expiry_without_traceback(tmp_path: Path) -> None:
    validator = load_script("validate-legacy-impact")
    path = tmp_path / "spec.md"
    path.write_text(
        """## Legacy Impact

Classification: `retain-with-exception`
owner: platform
expiry: 2099-02-30
removal trigger: migration complete
retirement task: T217
risk: bounded compatibility risk
validation: focused migration test
reason: required for existing clients
""",
        encoding="utf-8",
    )

    errors = validator.validate(path)

    assert any("invalid ISO expiry date" in error for error in errors)


def test_legacy_validator_requires_exact_classification_and_exception_labels(tmp_path: Path) -> None:
    validator = load_script("validate-legacy-impact")
    path = tmp_path / "spec.md"
    path.write_text(
        """## Legacy Impact

Classification: `retain-with-exception`
ownerish: platform
expiry: 2099-12-31
removal trigger: migration complete
retirement task: T217
risk: bounded compatibility risk
validation: focused migration test
reason: required for existing clients

## Other section
Classification: `untouched`
""",
        encoding="utf-8",
    )

    errors = validator.validate(path)

    assert any("needs owner" in error for error in errors)
    assert not any("exactly one Classification" in error for error in errors)


def test_legacy_exception_requires_risk_validation_and_reason(tmp_path: Path) -> None:
    validator = load_script("validate-legacy-impact")
    path = tmp_path / "spec.md"
    path.write_text(
        """## Legacy Impact

Classification: `retain-with-exception`
owner: platform
expiry: 2099-12-31
removal trigger: migration complete
retirement task: T217
""",
        encoding="utf-8",
    )

    errors = validator.validate(path)

    assert any("needs risk" in error for error in errors)
    assert any("needs validation" in error for error in errors)
    assert any("needs reason" in error for error in errors)


def test_changelog_fragment_rejects_credential_assignment(tmp_path: Path) -> None:
    validator = load_script("validate-changelog-fragments")
    fragment = tmp_path / "changes" / "unreleased" / "F216.yaml"
    fragment.parent.mkdir(parents=True)
    fragment.write_text(
        '''schema_version: 1
feature_id: 216
category: Changed
summary: "Добавлена проверка"
issue: 6090
tasks: T001
compatibility: "нет"
release_notes: "Пароль: password = RealCredential123456"
''',
        encoding="utf-8",
    )

    errors = validator.validate(tmp_path)

    assert any("forbidden secret/private/path token" in error for error in errors)


def test_changelog_fragment_allows_high_risk_validation_lane(tmp_path: Path) -> None:
    validator = load_script("validate-changelog-fragments")
    fragment = tmp_path / "changes" / "unreleased" / "F216.yaml"
    fragment.parent.mkdir(parents=True)
    fragment.write_text(
        '''schema_version: 1
feature_id: 216
category: Changed
summary: "Добавлена проверка"
issue: 6090
tasks: [T001]
compatibility: "нет"
validation_lane: "high-risk-product"
release_notes: "Русские заметки"
known_limitations:
  - "Ограничения отсутствуют"
''',
        encoding="utf-8",
    )

    assert validator.validate(tmp_path) == []


def test_agent_context_requires_object_branch_and_full_source_sha(tmp_path: Path) -> None:
    validator = load_script("validate-agent-context")
    pointer = tmp_path / ".specify" / "feature.json"
    pointer.parent.mkdir()
    pointer.write_text("[]\n", encoding="utf-8")
    assert any("object" in error for error in validator.validate(tmp_path))

    pointer.write_text(
        json.dumps(
            {
                "feature_directory": "specs/001-example",
                "feature_id": "001",
                "owner": "test",
                "risk_lane": "tiny-low-risk",
                "owned_paths": ["specs/001-example"],
                "branch": "test/001-example",
                "source_sha": "abc1234",
            }
        ),
        encoding="utf-8",
    )
    assert any("full 40-character" in error for error in validator.validate(tmp_path))


def test_agent_context_accepts_four_digit_feature_directory(tmp_path: Path) -> None:
    validator = load_script("validate-agent-context")
    feature = tmp_path / "specs/1000-example"
    feature.mkdir(parents=True)
    (feature / "spec.md").write_text("# Example\n", encoding="utf-8")
    pointer = tmp_path / ".specify" / "feature.json"
    pointer.parent.mkdir()
    pointer.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "feature_directory": "specs/1000-example",
                "feature_id": "1000",
                "owner": "test",
                "risk_lane": "tiny-low-risk",
                "owned_paths": ["specs/1000-example"],
                "branch": "test/1000-example",
                "source_sha": "a" * 40,
            }
        ),
        encoding="utf-8",
    )

    errors = validator.validate(tmp_path)

    assert not any("feature_directory must match" in error for error in errors)


def test_context_updater_target_stays_outside_root_instruction_chain() -> None:
    config = (ROOT / ".specify/extensions/agent-context/agent-context-config.yml").read_text(
        encoding="utf-8"
    )
    assert 'context_file: ".dev/active-feature-context.md"' in config


def test_issue_canon_pr_template_keeps_feature_and_legacy_gates() -> None:
    template = (ROOT / ".specify/extensions/github-issue-canon/templates/github/pull_request_template.md").read_text(
        encoding="utf-8"
    )
    for marker in ("## Feature identity", "Exact source SHA", "## Legacy Impact"):
        assert marker in template


def test_issue_canon_ensure_preserves_project_checks(tmp_path: Path) -> None:
    result = subprocess.run(
        [sys.executable, "-B", "-I", "-c", '''
import hashlib
import sys
from pathlib import Path
from unittest.mock import patch
source, root = map(Path, sys.argv[1:])
ext = source / ".specify/extensions/github-issue-canon"
sys.path.insert(0, str(ext / "scripts"))
import ensure_issue_canon as ensure
import issue_canon_common as common
template = root / ".github/pull_request_template.md"
template.parent.mkdir(parents=True)
expected = (source / ".github/pull_request_template.md").read_bytes()
template.write_bytes(expected)
digest = hashlib.sha256(expected).hexdigest()
for name in (b"governance-fast", b"macos-pr", b"pr-metadata", b"## Feature identity", b"## Legacy Impact"):
    assert name in expected
with (patch.object(ensure, "repo_root", return_value=root),
      patch.object(ensure, "extension_root", return_value=ext),
      patch.object(ensure, "repo_slug", return_value="owner/repo"),
      patch.object(ensure, "current_feature", return_value="211"),
      patch.object(ensure, "ensure_labels"),
      patch.object(common, "run", side_effect=AssertionError("unexpected GitHub call"))):
    for _ in range(2):
        assert ensure.main() == 0
        assert template.read_bytes() == expected
        assert hashlib.sha256(template.read_bytes()).hexdigest() == digest
''', str(ROOT), str(tmp_path)],
        capture_output=True, text=True, check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_changelog_required_fields_must_be_top_level(tmp_path: Path) -> None:
    validator = load_script("validate-changelog-fragments")
    directory = tmp_path / "changes" / "unreleased"
    directory.mkdir(parents=True)
    (directory / "F217.yaml").write_text(
        """metadata:
  feature_id: 217
  schema_version: 1
  category: Changed
  summary: "Русское описание"
  issue: 1
  tasks: [T001]
  compatibility: "нет"
  release_notes: "Русские заметки"
""",
        encoding="utf-8",
    )

    errors = validator.validate(tmp_path)

    assert any("missing schema_version" in error for error in errors)
    assert any("feature_id" in error for error in errors)


def test_changelog_empty_required_field_is_rejected(tmp_path: Path) -> None:
    validator = load_script("validate-changelog-fragments")
    directory = tmp_path / "changes" / "unreleased"
    directory.mkdir(parents=True)
    (directory / "F217.yaml").write_text(
        """schema_version: 1
feature_id:
category: Changed
summary: "Русское описание"
issue: 1
tasks: [T001]
compatibility: "нет"
release_notes: "Русские заметки"
""",
        encoding="utf-8",
    )

    errors = validator.validate(tmp_path)

    assert any("missing feature_id" in error for error in errors)


def test_changelog_malformed_feature_id_is_rejected(tmp_path: Path) -> None:
    validator = load_script("validate-changelog-fragments")
    directory = tmp_path / "changes" / "unreleased"
    directory.mkdir(parents=True)
    (directory / "F217.yaml").write_text(
        """schema_version: 1
feature_id: F217
category: Changed
summary: "Русское описание"
issue: 1
tasks: [T001]
compatibility: "нет"
release_notes: "Русские заметки"
""",
        encoding="utf-8",
    )

    errors = validator.validate(tmp_path)

    assert any("feature_id must be numeric" in error for error in errors)


def test_feature_claim_rejects_corrupt_shared_state_and_keeps_offline_draft_explicit() -> None:
    validator = load_script("claim-feature")
    import subprocess
    import tempfile

    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        subprocess.run(["git", "init", "-q"], cwd=root, check=True)
        subprocess.run(["git", "config", "user.email", "test@example.invalid"], cwd=root, check=True)
        subprocess.run(["git", "config", "user.name", "Governance Test"], cwd=root, check=True)
        (root / ".keep").write_text("fixture\n", encoding="utf-8")
        subprocess.run(["git", "add", ".keep"], cwd=root, check=True)
        subprocess.run(["git", "commit", "-qm", "fixture"], cwd=root, check=True)
        common = Path(
            subprocess.check_output(["git", "rev-parse", "--git-common-dir"], cwd=root, text=True).strip()
        )
        if not common.is_absolute():
            common = root / common
        claims = common / "feature-claims.json"
        claims.write_text('{"216": []}\n', encoding="utf-8")
        try:
            validator._local_claim_records(root)
        except SystemExit as exc:
            assert "shared claim state is corrupt" in str(exc)
        else:
            raise AssertionError("corrupt shared claim state was accepted")

        claims.unlink()
        draft = validator.claim(root, 216, issue_number=None, branch="draft/216-x", slug="x", offline=True)
        assert draft["status"] == "draft"


def test_feature_claim_can_upgrade_matching_offline_draft(monkeypatch) -> None:
    validator = load_script("claim-feature")
    import subprocess
    import tempfile

    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        subprocess.run(["git", "init", "-q"], cwd=root, check=True)
        subprocess.run(["git", "config", "user.email", "test@example.invalid"], cwd=root, check=True)
        subprocess.run(["git", "config", "user.name", "Governance Test"], cwd=root, check=True)
        (root / ".keep").write_text("fixture\n", encoding="utf-8")
        subprocess.run(["git", "add", ".keep"], cwd=root, check=True)
        subprocess.run(["git", "commit", "-qm", "fixture"], cwd=root, check=True)
        validator.claim(root, 216, issue_number=None, branch="draft/216-x", slug="x", offline=True)
        monkeypatch.setattr(validator, "_github_ids", lambda *args, **kwargs: set())
        monkeypatch.setattr(validator, "_github_umbrella", lambda *args, **kwargs: None)
        upgraded = validator.claim(root, 216, issue_number=6090, branch="draft/216-x", slug="x", offline=False)
        assert upgraded["status"] == "reserved"
        assert upgraded["issue_number"] == 6090
        assert validator._local_claim_records(root)["216"]["issue_number"] == 6090


def test_feature_claim_requires_feature_label_on_github_umbrella(monkeypatch, tmp_path: Path) -> None:
    validator = load_script("claim-feature")

    def fake_run(*args, **kwargs):
        return subprocess.CompletedProcess(
            args[0],
            0,
            stdout=json.dumps(
                {
                    "number": 6090,
                    "state": "OPEN",
                    "title": "[216] Development governance harness",
                    "body": "Feature ID: 216",
                    "labels": [],
                }
            ),
        )

    monkeypatch.setattr(validator.subprocess, "run", fake_run)
    try:
        validator._github_umbrella(tmp_path, 6090, 216)
    except SystemExit as exc:
        assert "must have label feature:216" in str(exc)
    else:
        raise AssertionError("umbrella without feature label was accepted")


def test_feature_claim_validates_umbrella_before_collision(monkeypatch, tmp_path: Path) -> None:
    validator = load_script("claim-feature")
    calls: list[tuple[int, int]] = []

    monkeypatch.setattr(validator, "_assert_clean_worktree", lambda _root: None)
    monkeypatch.setattr(validator, "_github_umbrella", lambda _root, issue, feature: calls.append((issue, feature)))
    monkeypatch.setattr(validator, "_git_refs", lambda _root, strict=False: [])
    monkeypatch.setattr(validator, "_local_claim_records", lambda _root: {})
    monkeypatch.setattr(validator, "_github_ids", lambda *args, **kwargs: {216})

    try:
        validator.claim(
            tmp_path,
            216,
            issue_number=6090,
            branch="codex/216-x",
            slug="x",
            offline=False,
        )
    except SystemExit as exc:
        assert "collision" in str(exc)
    else:
        raise AssertionError("feature collision was accepted")
    assert calls == [(6090, 216)]


def test_feature_claim_github_timeout_fails_closed(monkeypatch, tmp_path: Path) -> None:
    validator = load_script("claim-feature")

    def fake_run(command, **kwargs):
        if command[:2] == ["git", "config"]:
            return subprocess.CompletedProcess(command, 0, stdout="https://github.com/example/project.git\n")
        raise subprocess.TimeoutExpired(command, kwargs.get("timeout", 0))

    monkeypatch.setattr(validator.subprocess, "run", fake_run)
    try:
        validator._github_ids(tmp_path, strict=True)
    except SystemExit as exc:
        assert "cannot inspect complete GitHub issue/PR history" in str(exc)
        assert "use --offline" in str(exc)
    else:
        raise AssertionError("GitHub timeout was not treated as a fail-closed error")


def test_feature_claim_bounded_lookup_uses_exact_candidate_search(monkeypatch, tmp_path: Path) -> None:
    validator = load_script("claim-feature")
    calls: list[list[str]] = []

    def fake_run(command, **kwargs):
        calls.append(command)
        if command[:2] == ["git", "config"]:
            return subprocess.CompletedProcess(command, 0, stdout="https://github.com/example/project.git\n")
        assert "--paginate" not in command
        return subprocess.CompletedProcess(command, 0, stdout=json.dumps({"total_count": 0, "items": []}))

    monkeypatch.setattr(validator.subprocess, "run", fake_run)
    assert validator._github_ids(tmp_path, strict=True, candidates={234}) == set()
    assert len(calls) == 6  # remote lookup plus five exact marker queries
    assert all("234" in " ".join(call) for call in calls[1:])


def test_feature_claim_excludes_requested_branch_from_collision_refs() -> None:
    validator = load_script("claim-feature")
    refs = [
        "codex/234-process-closeout",
        "origin/codex/234-process-closeout",
        "origin/codex/235-other",
    ]
    assert validator._refs_without_requested_branch(refs, "codex/234-process-closeout") == [
        "origin/codex/235-other"
    ]


def test_feature_claim_allocate_reuses_requested_issue_in_second_probe(monkeypatch, tmp_path: Path) -> None:
    validator = load_script("claim-feature")
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    subprocess.run(["git", "config", "user.email", "test@example.invalid"], cwd=tmp_path, check=True)
    subprocess.run(["git", "config", "user.name", "Governance Test"], cwd=tmp_path, check=True)
    (tmp_path / ".keep").write_text("fixture\n", encoding="utf-8")
    subprocess.run(["git", "add", ".keep"], cwd=tmp_path, check=True)
    subprocess.run(["git", "commit", "-qm", "fixture"], cwd=tmp_path, check=True)
    seen: list[int | None] = []

    monkeypatch.setattr(validator, "_github_umbrella", lambda *_args: None)
    monkeypatch.setattr(validator, "_git_refs", lambda _root, strict=False: ["codex/001-old"])
    def github_ids(_root, **kwargs):
        seen.append(kwargs.get("exclude_issue"))
        return {2} if kwargs["candidates"] == {2} else set()

    monkeypatch.setattr(validator, "_github_ids", github_ids)

    assert validator.main(
        [
            "--root",
            str(tmp_path),
            "--allocate",
            "--issue-number",
            "6090",
            "--branch",
            "codex/003-x",
            "--slug",
            "x",
            "--json",
        ]
    ) == 0
    assert seen == [6090, 6090]


def _closeout_issue(comment: str) -> dict[str, object]:
    return {
        "number": 6337,
        "title": "[231][P1][capture] T001: Реализовать путь локальной записи",
        "body": "Spec tasks: T001",
        "comments": [{"body": comment}],
    }


def _closeout_comment(*, sha: str = "a" * 40, result: str = "PASS", run: str = "123") -> str:
    return f"""Готово.

Что закрыто:
- T001

Почему это важно:
- Проверяем трассируемость.

Как проверено:
- Exact source SHA: {sha}
- PR SHA: {sha}
- Candidate SHA: {sha}
- governance-fast: {result} (https://github.com/yshishenya/graf/actions/runs/{run})
- release-full: PASS (https://github.com/yshishenya/graf/actions/runs/456)

Что не входит:
- Legacy cleanup.

Связи:
- Spec task: T001
- PR: #6383
"""


def test_issue_closeout_requires_positive_run_bound_governance_evidence() -> None:
    validator = load_script("validate-issue-closeout")
    tasks = "- [X] T001 Реализовать (Issue #6337)\n"
    assert validator.validate(_closeout_issue(_closeout_comment()), tasks, expected_sha="a" * 40) == []
    assert any(
        "governance-fast PASS with a run URL" in error
        for error in validator.validate(
            _closeout_issue(_closeout_comment(result="FAIL")), tasks, expected_sha="a" * 40
        )
    )


def test_issue_closeout_requires_positive_run_bound_release_evidence() -> None:
    validator = load_script("validate-issue-closeout")
    tasks = "- [X] T001 Реализовать (Issue #6337)\n"
    comment = _closeout_comment().replace(
        "- release-full: PASS (https://github.com/yshishenya/graf/actions/runs/456)\n",
        "",
    )
    assert validator.validate(_closeout_issue(comment), tasks, expected_sha="a" * 40) == []
    errors = validator.validate(
        _closeout_issue(comment),
        tasks,
        expected_sha="a" * 40,
        require_release_full=True,
    )
    assert any("release-full PASS with a run URL" in error for error in errors)
    assert any(
        "governance-fast PASS with a run URL" in error
        for error in validator.validate(
            _closeout_issue(_closeout_comment(run="")), tasks, expected_sha="a" * 40
        )
    )


def test_issue_closeout_requires_expected_sha_for_non_self_test_validation() -> None:
    validator = load_script("validate-issue-closeout")
    tasks = "- [X] T001 Реализовать (Issue #6337)\n"
    errors = validator.validate(_closeout_issue(_closeout_comment()), tasks)
    assert any("expected exact SHA is required" in error for error in errors)


def test_issue_closeout_uses_only_canonical_task_ownership_fields() -> None:
    validator = load_script("validate-issue-closeout")
    issue = _closeout_issue(_closeout_comment()).copy()
    issue["body"] = "Spec tasks: T001\nЗависимость: T002\nЗаметки: T003"
    tasks = "- [X] T001 Реализовать (Issue #6337)\n- [ ] T002 Зависимость (Issue #999)\n"
    assert validator.validate(issue, tasks, expected_sha="a" * 40) == []


def test_issue_closeout_requires_task_backed_issue_link_not_umbrella_only() -> None:
    validator = load_script("validate-issue-closeout")
    tasks = "- [X] T001 Реализовать (Issue #6386; umbrella #6337)\n"
    task_issue = _closeout_issue(_closeout_comment()).copy()
    task_issue["number"] = 6386
    assert validator.validate(task_issue, tasks, expected_sha="a" * 40) == []
    umbrella_issue = _closeout_issue(_closeout_comment()).copy()
    umbrella_issue["number"] = 6337
    errors = validator.validate(umbrella_issue, tasks, expected_sha="a" * 40)
    assert any("is not linked to issue #6337" in error for error in errors)


def test_issue_closeout_preserves_standalone_github_issue_mapping_rows() -> None:
    validator = load_script("validate-issue-closeout")
    tasks = "- [X] T001 Реализовать\n\n## GitHub issue links\n- T001 (Issue #6337)\n"
    assert validator.validate(_closeout_issue(_closeout_comment()), tasks, expected_sha="a" * 40) == []


def test_issue_closeout_reads_task_issue_link_from_indented_continuation_line() -> None:
    validator = load_script("validate-issue-closeout")
    tasks = "- [X] T001 Реализовать\n  (Issue #6337; umbrella #6385).\n"
    assert validator.validate(_closeout_issue(_closeout_comment()), tasks, expected_sha="a" * 40) == []


def test_issue_closeout_rejects_unchecked_task_with_complete_closure_evidence() -> None:
    validator = load_script("validate-issue-closeout")
    tasks = "- [ ] T001 Реализовать (Issue #6337)\n"
    errors = validator.validate(_closeout_issue(_closeout_comment()), tasks, expected_sha="a" * 40)
    assert any("unchecked or missing tasks" in error for error in errors)


def test_issue_closeout_rejects_wrapped_umbrella_issue_as_task_owner() -> None:
    validator = load_script("validate-issue-closeout")
    tasks = "- [X] T001 Реализовать\n  (umbrella issue #6337).\n"
    errors = validator.validate(_closeout_issue(_closeout_comment()), tasks, expected_sha="a" * 40)
    assert any("is not linked to issue #6337" in error for error in errors)


def test_feature_closeout_requires_closed_unique_children_and_umbrella_last() -> None:
    validator = load_script("validate-issue-closeout")
    tasks = "- [X] T001 Реализовать (Issue #6337)\n- [X] T017 Завершить (Issue #6415)\n"
    child = {
        **_closeout_issue(_closeout_comment()),
        "state": "CLOSED",
        "closedAt": "2026-09-04T10:00:00Z",
    }
    umbrella = {
        "number": 6415,
        "title": "[236][P1][governance] T017: Завершить фичу",
        "state": "CLOSED",
        "closedAt": "2026-09-04T10:01:00Z",
        "comments": [{"body": _closeout_comment().replace("T001", "T017")}],
    }
    assert validator.validate_feature(
        [child, umbrella],
        tasks,
        "a" * 40,
        6415,
        require_release_full=True,
    ) == []

    open_child = {**child, "state": "OPEN", "closedAt": None}
    errors = validator.validate_feature([open_child, umbrella], tasks, "a" * 40, 6415)
    assert any("issue #6337 for T001 is still open" in error for error in errors)

    early_umbrella = {**umbrella, "closedAt": "2026-09-04T09:59:00Z"}
    errors = validator.validate_feature([child, early_umbrella], tasks, "a" * 40, 6415)
    assert any("was closed before child issue #6337" in error for error in errors)

    equal_umbrella = {**umbrella, "closedAt": child["closedAt"]}
    errors = validator.validate_feature([child, equal_umbrella], tasks, "a" * 40, 6415)
    assert any("was closed before child issue #6337" in error for error in errors)

    t000_umbrella = {**umbrella, "title": "[236][P1][governance] T000: Временная резервация"}
    errors = validator.validate_feature([child, t000_umbrella], tasks, "a" * 40, 6415)
    assert any("cannot be closed with temporary T000" in error for error in errors)


def test_feature_closeout_validates_umbrella_owned_task_without_weakening_gates() -> (
    None
):
    validator = load_script("validate-issue-closeout")
    tasks = "- [X] T001 Реализовать (Issue #6337)\n- [X] T017 Завершить (Issue #6415)\n"
    child = {
        **_closeout_issue(_closeout_comment()),
        "state": "CLOSED",
        "closedAt": "2026-09-04T10:00:00Z",
    }
    comment = _closeout_comment().replace("T001", "T017")
    umbrella = {
        "number": 6415,
        "title": "[236][P1][governance] T017: Завершить фичу",
        "body": "Spec tasks: T017\nЗависимость: T999",
        "state": "OPEN",
        "closedAt": None,
        "comments": [{"body": comment}],
    }
    assert (
        validator.validate_feature(
            [child, umbrella], tasks, "a" * 40, 6415, allow_open_umbrella=True
        )
        == []
    )
    closed = {**umbrella, "state": "CLOSED", "closedAt": "2026-09-04T10:01:00Z"}
    assert validator.validate_feature([child, closed], tasks, "a" * 40, 6415) == []
    assert validator.validate_feature([child, umbrella], tasks, "a" * 40, 6415)

    for invalid_state in ("UNKNOWN", "", None):
        errors = validator.validate_feature(
            [child, {**umbrella, "state": invalid_state}], tasks, "a" * 40, 6415,
            allow_open_umbrella=True,
        )
        assert any("issue #6415 for T017 is still open" in error for error in errors)

    for invalid_tasks, invalid_umbrella, invalid_child, expected in [
        (
            tasks.replace("[X] T017", "[ ] T017"),
            umbrella,
            child,
            "unchecked or missing tasks: T017",
        ),
        (
            tasks.replace("Issue #6415", "Issue #999"),
            umbrella,
            child,
            "T017 is not linked to issue #6415",
        ),
        (
            tasks,
            umbrella,
            {**child, "body": "Spec tasks: T001, T017"},
            "T017 has duplicate issue owners",
        ),
        (
            tasks,
            {**umbrella, "body": "Spec tasks: T017, T999"},
            child,
            "issue #6415 is orphaned: T999",
        ),
        (
            tasks,
            {**umbrella, "comments": []},
            child,
            "missing the required Russian closure comment",
        ),
        (
            tasks,
            {**umbrella, "comments": [{"body": comment.replace("PR: #6383", "")}]},
            child,
            "must name a PR number",
        ),
        (
            tasks,
            {**umbrella, "comments": [{"body": comment.replace("a" * 40, "b" * 40)}]},
            child,
            "SHA does not match",
        ),
        (
            tasks,
            {
                **umbrella,
                "comments": [
                    {
                        "body": comment.replace(
                            "governance-fast: PASS", "governance-fast: FAIL"
                        )
                    }
                ],
            },
            child,
            "governance-fast PASS",
        ),
        (
            tasks,
            {**closed, "title": "[236][P1][governance] T000: Временная резервация"},
            child,
            "cannot be closed with temporary T000",
        ),
        (
            tasks,
            umbrella,
            {**child, "state": "OPEN", "closedAt": None},
            "issue #6337 for T001 is still open",
        ),
        (
            tasks,
            {**closed, "closedAt": "2026-09-04T09:59:00Z"},
            child,
            "was closed before child issue #6337",
        ),
        (
            tasks,
            {**closed, "closedAt": child["closedAt"]},
            child,
            "was closed before child issue #6337",
        ),
        (tasks, {**closed, "closedAt": None}, child, "has no valid closedAt timestamp"),
    ]:
        errors = validator.validate_feature(
            [invalid_child, invalid_umbrella],
            invalid_tasks,
            "a" * 40,
            6415,
            allow_open_umbrella=True,
        )
        assert any(expected in error for error in errors), (expected, errors)


def test_feature_closeout_rejects_duplicate_task_rows() -> None:
    validator = load_script("validate-issue-closeout")
    tasks = "# Tasks\n\n- [ ] T001 Черновик (Issue #6337)\n- [X] T001 Дубль (Issue #6337)\n"
    child = {
        **_closeout_issue(_closeout_comment()),
        "state": "CLOSED",
        "closedAt": "2026-09-04T10:00:00Z",
    }
    umbrella = {
        "number": 6415,
        "title": "[236][P1][governance] T017: Завершить фичу",
        "state": "OPEN",
        "closedAt": None,
        "comments": [],
    }
    errors = validator.validate_feature(
        [child, umbrella], tasks, "a" * 40, 6415, allow_open_umbrella=True
    )
    assert any("duplicate checkbox rows for T001" in error for error in errors)


def test_feature_closeout_rejects_missing_duplicate_and_orphan_task_owners() -> None:
    validator = load_script("validate-issue-closeout")
    tasks = "- [X] T001 Реализовать (Issue #6337)\n- [X] T002 Проверить (Issue #6338)\n"
    first = {
        **_closeout_issue(_closeout_comment()),
        "state": "CLOSED",
        "closedAt": "2026-09-04T10:00:00Z",
    }
    duplicate = {
        **first,
        "number": 6339,
        "title": "[236][P1][tests] T001: Дубль",
    }
    orphan = {
        **first,
        "number": 6340,
        "title": "[236][P1][tests] T999: Лишняя задача",
        "body": "Spec tasks: T999",
    }
    umbrella = {
        "number": 6415,
        "title": "[236][P1][governance] T000: Реализовать фичу",
        "state": "OPEN",
        "closedAt": None,
        "comments": [],
    }
    errors = validator.validate_feature(
        [first, duplicate, orphan, umbrella],
        tasks,
        "a" * 40,
        6415,
        allow_open_umbrella=True,
    )
    assert any("T001 has duplicate issue owners" in error for error in errors)
    assert any("T002 has no task-backed issue" in error for error in errors)
    assert any("issue #6340 is orphaned" in error for error in errors)


def test_feature_closeout_verifies_github_workflow_conclusion_and_head_sha(monkeypatch) -> None:
    validator = load_script("validate-issue-closeout")
    issue = {
        **_closeout_issue(_closeout_comment()),
        "state": "CLOSED",
        "closedAt": "2026-09-04T10:00:00Z",
    }
    runs = {
        "123": {
            "conclusion": "success",
            "workflowName": "governance-fast",
            "headSha": "a" * 40,
            "event": "pull_request",
            "workflowPath": ".github/workflows/governance-fast.yml",
            "pullRequestNumbers": [6383],
        },
        "456": {
            "conclusion": "success",
            "workflowName": "release-full",
            "headSha": "a" * 40,
            "event": "workflow_dispatch",
            "workflowPath": ".github/workflows/release-full.yml",
            "pullRequestNumbers": [],
        },
    }
    monkeypatch.setattr(validator, "_github_run", lambda _repo, run_id: runs[run_id])
    pr = {
        "state": "MERGED",
        "mergedAt": "2026-09-04T09:00:00Z",
        "headRefOid": "a" * 40,
        "body": "Refs #6337",
    }
    monkeypatch.setattr(validator, "_github_pr", lambda _repo, _number: pr)
    proof_calls = []
    monkeypatch.setattr(validator, "_github_pr_checks", lambda *args: proof_calls.append(args) or {})
    assert validator.verify_feature_runs(
        "yshishenya/graf",
        [issue],
        "a" * 40,
        require_release_full=True,
    ) == []

    # GitHub may clear the run's pull_requests array after a rebase merge.
    # Only the mandatory complete proof binds it to this exact PR/run.
    runs["123"] = {**runs["123"], "pullRequestNumbers": []}
    assert validator.verify_feature_runs(
        "yshishenya/graf",
        [issue],
        "a" * 40,
        require_release_full=True,
    ) == []

    # Repeated PRs for this SHA must not trigger a commit lookup.
    monkeypatch.setattr(validator.subprocess, "run", lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("unexpected commit lookup")))
    proof_calls.clear()
    errors = validator.verify_feature_runs(
        "yshishenya/graf",
        [issue],
        "a" * 40,
        require_release_full=True,
    )
    assert errors == []
    assert proof_calls == [("yshishenya/graf", 6383, "a" * 40, "123")]

    runs["456"] = {**runs["456"], "headSha": "b" * 40}
    errors = validator.verify_feature_runs(
        "yshishenya/graf",
        [issue],
        "a" * 40,
        require_release_full=True,
    )
    assert any("SHA does not match release-full evidence" in error for error in errors)

    runs["456"] = {**runs["456"], "headSha": "a" * 40, "workflowPath": ".github/workflows/other.yml"}
    errors = validator.verify_feature_runs(
        "yshishenya/graf",
        [issue],
        "a" * 40,
        require_release_full=True,
    )
    assert any("is not workflow path .github/workflows/release-full.yml" in error for error in errors)

    runs["456"] = {**runs["456"], "workflowPath": ".github/workflows/release-full.yml"}
    runs["123"] = {**runs["123"], "pullRequestNumbers": [9999]}
    errors = validator.verify_feature_runs(
        "yshishenya/graf",
        [issue],
        "a" * 40,
        require_release_full=True,
    )
    assert any("is not uniquely bound to PR #6383" in error for error in errors)

    pr["body"] = "Refs #9999"
    errors = validator.verify_feature_runs(
        "yshishenya/graf",
        [issue],
        "a" * 40,
        require_release_full=True,
    )
    assert any("is not explicitly linked from PR #6383" in error for error in errors)


def test_package_safety_allows_documentation_examples_but_rejects_credentials(tmp_path: Path) -> None:
    validator = load_harness_validators()
    (tmp_path / "README.md").write_text("Use `secret:` and `password =` as field names.\n", encoding="utf-8")
    assert validator.package_safety(tmp_path) == []

    (tmp_path / "config.py").write_text('password = "not-a-real-but-long-value"\n', encoding="utf-8")
    errors = validator.package_safety(tmp_path)
    assert any("forbidden secret/private content" in error for error in errors)

    (tmp_path / "env.py").write_text(
        "GITHUB_" + "TOKEN=abcdefghijk\n"
        "SIGNED_" + "URL=https://example.invalid/path\n",
        encoding="utf-8",
    )
    errors = validator.package_safety(tmp_path)
    assert any("forbidden secret/private content" in error for error in errors)


def test_package_safety_rejects_each_quoted_or_prefixed_assignment(tmp_path: Path) -> None:
    validator = load_harness_validators()
    path = tmp_path / "config.txt"
    value = "synthetic-" * 3
    for text in (
        json.dumps({"api_key": value}),
        json.dumps({"enabled": True, "token": value}),
        json.dumps({"password": value}, indent=2),
        "{'secret': '" + value + "'}",
        '"cookie": "' + value + '"',
        f"GITHUB_TOKEN={value}",
        f"SERVICE_GITHUB_TOKEN={value}",
        f"APP_API_KEY={value}",
        f"DB_PASSWORD={value}",
        f"SIGNED_URL={value}",
        f"Authorization: Bearer {value}",
    ):
        path.write_text(text, encoding="utf-8")
        assert validator.package_safety(tmp_path) == ["forbidden secret/private content: config.txt"]
    for text in (
        "Use `secret:` and `password =` as field names.\n",
        'config = {"api_key": value}\n',
        "token = result\n",
    ):
        path.write_text(text, encoding="utf-8")
        assert validator.package_safety(tmp_path) == []


def _context_pointer(feature_directory: str = "specs/001-example", feature_id: str = "001") -> dict[str, object]:
    return {
        "schema_version": 1,
        "feature_directory": feature_directory,
        "feature_id": feature_id,
        "branch": "test/001-example",
        "source_sha": "a" * 40,
        "owner": "test",
        "risk_lane": "tiny-low-risk",
        "owned_paths": [feature_directory],
    }


def test_portable_context_requires_existing_spec_and_matching_feature_id(tmp_path: Path) -> None:
    validator = load_harness_validators()
    pointer = tmp_path / ".specify" / "feature.json"
    pointer.parent.mkdir()
    pointer.write_text(json.dumps(_context_pointer()), encoding="utf-8")

    errors = validator.context(tmp_path)

    assert any("feature_directory and spec.md must exist" in error for error in errors)

    feature_dir = tmp_path / "specs/001-example"
    feature_dir.mkdir(parents=True)
    (feature_dir / "spec.md").write_text("# Example\n", encoding="utf-8")
    pointer.write_text(json.dumps(_context_pointer(feature_id="002")), encoding="utf-8")

    errors = validator.context(tmp_path)

    assert any("feature_id must match feature_directory" in error for error in errors)


def test_portable_context_binds_branch_and_head_when_checkout_is_git(tmp_path: Path) -> None:
    validator = load_harness_validators()
    (tmp_path / "specs/001-example").mkdir(parents=True)
    (tmp_path / "specs/001-example/spec.md").write_text("# Example\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    subprocess.run(["git", "config", "user.email", "test@example.invalid"], cwd=tmp_path, check=True)
    subprocess.run(["git", "config", "user.name", "Governance Test"], cwd=tmp_path, check=True)
    subprocess.run(["git", "add", "."], cwd=tmp_path, check=True)
    subprocess.run(["git", "commit", "-qm", "fixture"], cwd=tmp_path, check=True)
    branch = subprocess.check_output(["git", "branch", "--show-current"], cwd=tmp_path, text=True).strip()
    sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=tmp_path, text=True).strip()
    pointer = tmp_path / ".specify" / "feature.json"
    pointer.parent.mkdir()
    pointer.write_text(json.dumps(_context_pointer() | {"branch": branch, "source_sha": sha}), encoding="utf-8")

    assert validator.context(tmp_path) == []
    pointer.write_text(json.dumps(_context_pointer() | {"branch": "wrong/branch", "source_sha": sha}), encoding="utf-8")
    assert any("branch mismatch" in error for error in validator.context(tmp_path))
    pointer.write_text(json.dumps(_context_pointer() | {"branch": branch, "source_sha": "b" * 40}), encoding="utf-8")
    assert any("does not match current HEAD" in error for error in validator.context(tmp_path))


def test_portable_context_rejects_feature_directory_symlink_escape(tmp_path: Path) -> None:
    validator = load_harness_validators()
    outside = tmp_path.parent / "outside-feature"
    outside.mkdir()
    (outside / "spec.md").write_text("# Outside\n", encoding="utf-8")
    (tmp_path / "specs").mkdir()
    (tmp_path / "specs/001-example").symlink_to(outside, target_is_directory=True)
    pointer = tmp_path / ".specify" / "feature.json"
    pointer.parent.mkdir()
    pointer.write_text(json.dumps(_context_pointer()), encoding="utf-8")

    errors = validator.context(tmp_path)

    assert any("remain inside the consumer root" in error for error in errors)


def test_ci_evidence_binds_source_revision_digest_to_observed_sha() -> None:
    validator = load_harness_validators()
    sha = "a" * 40
    evidence = {
        "run_id": "run-1",
        "lane": "fast",
        "requested_sha": sha,
        "observed_sha_start": sha,
        "observed_sha_end": sha,
        "status": "passed",
        "started_at": "2026-08-31T00:00:00Z",
        "finished_at": "2026-08-31T00:01:00Z",
        "commands": ["ci --fast"],
        "skipped_gates": [],
        "scope": "test",
        "artifact_digests": {
            "source-revision": "sha256:" + ("b" * 64),
        },
    }

    errors = validator.ci_evidence(evidence)

    assert any("source-revision artifact digest" in error for error in errors)


def test_ci_evidence_requires_ordered_rfc3339_utc_timestamps() -> None:
    validator = load_harness_validators()
    sha = "a" * 40
    evidence = {
        "run_id": "run-1",
        "lane": "fast",
        "requested_sha": sha,
        "observed_sha_start": sha,
        "observed_sha_end": sha,
        "status": "passed",
        "started_at": "2026-08-31T00:01:00Z",
        "finished_at": "2026-08-31T00:00:00Z",
        "commands": ["ci --fast"],
        "skipped_gates": [],
        "scope": "test",
        "artifact_digests": {"log": "sha256:" + "b" * 64},
    }

    errors = validator.ci_evidence(evidence)

    assert any("finished_at must be after started_at" in error for error in errors)
    errors = validator.ci_evidence(dict(evidence, started_at="2026-08-31T00:00:00+05:00"))
    assert any("RFC3339 UTC" in error for error in errors)


def test_ci_evidence_rejects_path_like_artifact_identity() -> None:
    validator = load_harness_validators()
    sha = "a" * 40
    evidence = {
        "run_id": "run-1",
        "lane": "fast",
        "requested_sha": sha,
        "observed_sha_start": sha,
        "observed_sha_end": sha,
        "status": "passed",
        "started_at": "2026-08-31T00:00:00Z",
        "finished_at": "2026-08-31T00:01:00Z",
        "commands": ["ci --fast"],
        "skipped_gates": [],
        "scope": "test",
        "artifact_digests": {"../release": "sha256:" + ("b" * 64)},
    }

    errors = validator.ci_evidence(evidence)

    assert any("invalid artifact name" in error for error in errors)


def _valid_pr_body(sha: str = "a" * 40) -> str:
    return f"""## Feature identity
- Feature ID: `F216`
- Umbrella issue: `#6090`
- Spec task IDs: `T042`

## Как проверено
- `pytest -q tests/governance`: passed
- Exact source SHA: {sha}

## Risk / validation lane
- Lane: significant-feature

## Issues
- Refs #6090

## Legacy Impact
- Classification: `untouched`

## Перед merge
- evidence recorded
"""


def test_pr_metadata_requires_concrete_issue_link_and_expected_sha() -> None:
    validator = load_script("validate-pr-metadata")
    sha = "a" * 40
    body = _valid_pr_body(sha)

    assert validator.validate(body, "216", title="[F216] Перестроить процесс", expected_sha=sha) == []
    assert validator.validate(body.replace("Classification: `untouched`", "Classification: `untouched`."), "216", title="[F216] Перестроить процесс", expected_sha=sha) == []
    # The body no longer has to repeat the head commit: an older line or no line is accepted.
    title = "[F216] Перестроить процесс"
    assert validator.validate(body, "216", title=title, expected_sha="b" * 40) == []
    without_line = "\n".join(line for line in body.splitlines() if "Exact source SHA" not in line) + "\n"
    assert without_line != body
    assert validator.validate(without_line, "216", title=title, expected_sha=sha) == []
    assert any("full 40-character" in error for error in validator.validate(body, "216", title=title, expected_sha="short"))
    assert any("issue linkage" in error for error in validator.validate(body.replace("Refs #6090", "Refs #___"), "216"))
    wrong_umbrella_link = body.replace("Refs #6090", "Refs #999")
    assert any("declared umbrella issue" in error for error in validator.validate(wrong_umbrella_link, "216"))


def test_pr_metadata_requires_matching_feature_id_prefix_in_title() -> None:
    validator = load_script("validate-pr-metadata")
    body = _valid_pr_body()

    assert any("PR title" in error for error in validator.validate(body, "216", title="Перестроить процесс"))
    assert any("mismatch" in error for error in validator.validate(body, "216", title="[F215] Перестроить процесс"))
    assert validator.validate(body, "216", title="[F216] Перестроить процесс") == []
    assert validator.validate(body, "216", title="[F215][F216] Подготовить release train") == []


def test_pr_metadata_cannot_choose_feature_id_from_untrusted_body() -> None:
    validator = load_script("validate-pr-metadata")
    body = _valid_pr_body().replace("F216", "F999")

    assert any("mismatch" in error for error in validator.validate(
        body,
        "216",
        title="[F999] Чужая фича",
        expected_sha="a" * 40,
    ))


def test_pr_metadata_allows_explicit_scoped_identity_without_feature_spec() -> None:
    validator = load_script("validate-pr-metadata")
    sha = "a" * 40
    body = _valid_pr_body(sha).replace("F216", "scoped")
    assert validator.validate(body, "scoped", expected_sha=sha, title="docs: Уточнить процесс", scoped=True) == []
    assert any(
        "scoped PR must declare" in error
        for error in validator.validate(
            body.replace("Feature ID: `scoped`", "Feature ID: `F216`"),
            "scoped",
            expected_sha=sha,
            title="docs: Уточнить процесс",
            scoped=True,
        )
    )
    assert any(
        "must not declare concrete Feature IDs" in error
        for error in validator.validate(
            body.replace("Feature ID: `scoped`", "Feature ID: `scoped`\n- Feature IDs: `F216`"),
            "scoped",
            expected_sha=sha,
            title="docs: Уточнить процесс",
            scoped=True,
        )
    )


def test_pr_metadata_supports_release_train_feature_set() -> None:
    validator = load_script("validate-pr-metadata")
    body = _valid_pr_body().replace(
        "## Feature identity\n- Feature ID: `F216`",
        "## Feature IDs\n- F216\n- F227",
    )

    assert validator.validate(
        body,
        "216,227",
        title="[F216][F227] Подготовить release train",
        expected_sha="a" * 40,
    ) == []


def test_pr_metadata_rejects_placeholder_legacy_and_empty_sections() -> None:
    validator = load_script("validate-pr-metadata")
    body = _valid_pr_body()

    placeholder = body.replace(
        "Classification: `untouched`",
        "Classification: `remove` / `retain-with-exception` / `untouched`",
    )
    assert any("Legacy Impact classification" in error for error in validator.validate(placeholder, "216"))

    empty = body.replace("## Issues\n- Refs #6090", "## Issues\n")
    assert any("empty PR section: ## Issues" in error for error in validator.validate(empty, "216"))

    for heading, content in (
        ("## Как проверено", "- `pytest -q tests/governance`: passed\n- Exact source SHA: " + "a" * 40),
        ("## Risk / validation lane", "- Lane: significant-feature"),
    ):
        empty_section = body.replace(f"{heading}\n{content}", f"{heading}\n")
        assert any(f"empty PR section: {heading}" in error for error in validator.validate(empty_section, "216"))


def test_pr_metadata_requires_machine_readable_lane_and_evidence() -> None:
    validator = load_script("validate-pr-metadata")
    body = _valid_pr_body()
    weak = body.replace("- `pytest -q tests/governance`: passed", "- validation will happen later")
    weak = weak.replace("- Lane: significant-feature", "- lane TBD")
    errors = validator.validate(weak, "216")
    assert any("validation lane" in error for error in errors)
    assert any("validation evidence" in error for error in errors)


EXCEPTION = {
    "owner": "platform",
    "expiry": "2099-12-31",
    "reason": "required for supported clients",
    "compatibility boundary": "clients before the migration cutoff",
    "removal trigger": "migration complete",
    "risk": "bounded client compatibility risk",
    "validation": "focused migration test",
    "retirement task": "F228 / T017 / #6255",
}


def exception_errors(tmp_path, consumer, fields):
    declaration = "- Classification: `retain-with-exception`\n" + "\n".join(
        f"- {field}: {value}" for field, value in fields
    ) + "\n"
    if consumer == "spec":
        path = tmp_path / "spec.md"
        path.write_text("## Legacy Impact\n" + declaration)
        return load_script("validate-legacy-impact").validate(path)
    body = _valid_pr_body().replace("- Classification: `untouched`", declaration)
    return load_script("validate-pr-metadata").validate(body, "216", title="[F216] Проверить исключение")


@pytest.mark.parametrize("consumer", ["spec", "pr"])
@pytest.mark.parametrize("field", EXCEPTION)
@pytest.mark.parametrize("mutation", ["missing", "empty", "duplicate", "placeholder"])
def test_finite_exception_rejects_incomplete_fields(tmp_path, consumer, field, mutation):
    fields = list(EXCEPTION.items())
    if mutation == "missing":
        fields = [(key, value) for key, value in fields if key != field]
    elif mutation == "duplicate":
        fields.append((field, EXCEPTION[field]))
    else:
        fields = [(key, ("" if mutation == "empty" else "<указать>") if key == field else value)
                  for key, value in fields]
    assert exception_errors(tmp_path, consumer, fields), (consumer, field, mutation)


@pytest.mark.parametrize("consumer", ["spec", "pr"])
@pytest.mark.parametrize("expiry", ["today", "yesterday", "2099-02-30", "20991231", "2099-12-31 later"])
def test_finite_exception_rejects_invalid_or_nonfuture_expiry(tmp_path, consumer, expiry):
    today = datetime.now(timezone.utc).date()
    expiry = {"today": today.isoformat(), "yesterday": (today - timedelta(days=1)).isoformat()}.get(expiry, expiry)
    assert exception_errors(tmp_path, consumer, {**EXCEPTION, "expiry": expiry}.items())


@pytest.mark.parametrize("consumer", ["spec", "pr"])
@pytest.mark.parametrize("task", ["T017", "F228 T017", "F228 #6255", "T017 #6255", "F228 T017 #0",
                                 "F228 F229 T017 #6255", "F228 T017 T018 #6255", "F228 T017 #6255 #6256"])
def test_finite_exception_requires_one_feature_task_issue(tmp_path, consumer, task):
    assert exception_errors(tmp_path, consumer, {**EXCEPTION, "retirement task": task}.items())


@pytest.mark.parametrize("consumer", ["spec", "pr"])
def test_finite_exception_accepts_complete_declaration_and_tomorrow(tmp_path, consumer):
    tomorrow = (datetime.now(timezone.utc).date() + timedelta(days=1)).isoformat()
    fields = {**EXCEPTION, "expiry": f"`{tomorrow}`"}
    assert exception_errors(tmp_path, consumer, fields.items()) == []


@pytest.mark.parametrize("consumer", ["spec", "pr"])
@pytest.mark.parametrize("placeholder", ["TODO", "tbd", "FIXME later", "___", "...", "N/A", "не указано", "`<owner>`"])
def test_finite_exception_rejects_template_values(tmp_path, consumer, placeholder):
    assert exception_errors(tmp_path, consumer, {**EXCEPTION, "owner": placeholder}.items())


def test_finite_exception_uses_utc_calendar(monkeypatch):
    validator = load_script("validate-legacy-impact")

    class UtcClock(datetime):
        @classmethod
        def now(cls, tz=None):
            assert tz is timezone.utc
            return cls(2030, 1, 2, 0, 1, tzinfo=tz)

    monkeypatch.setattr(validator, "datetime", UtcClock)
    for expiry, valid in (("2030-01-01", False), ("2030-01-02", False), ("2030-01-03", True)):
        fields = {**EXCEPTION, "expiry": expiry}
        errors = validator.validate_exception("\n".join(f"{key}: {value}" for key, value in fields.items()))
        assert (errors == []) == valid


@pytest.mark.parametrize("consumer", ["spec", "pr"])
@pytest.mark.parametrize("extra", ["", "invalid"])
def test_finite_exception_rejects_second_malformed_classification(tmp_path, consumer, extra):
    assert exception_errors(tmp_path, consumer, [*EXCEPTION.items(), ("Classification", extra)])


@pytest.mark.parametrize("consumer", ["spec", "pr"])
def test_finite_exception_cannot_hide_in_second_legacy_section(tmp_path, consumer):
    body = _valid_pr_body().replace("## Перед merge", "## Legacy Impact\n- Classification: `retain-with-exception`\n\n## Перед merge")
    if consumer == "spec":
        path = tmp_path / "spec.md"
        path.write_text(body)
        errors = load_script("validate-legacy-impact").validate(path)
    else:
        errors = load_script("validate-pr-metadata").validate(body, "216", title="[F216] Проверить разделы")
    assert errors


@pytest.mark.parametrize("consumer", ["spec", "pr"])
def test_finite_exception_real_cli_rejects_missing_fields(tmp_path, consumer):
    path = tmp_path / "body.md"
    if consumer == "spec":
        path.write_text("## Legacy Impact\nClassification: retain-with-exception\n")
        args = ["--feature", str(path)]
        script = "validate-legacy-impact.py"
    else:
        path.write_text(_valid_pr_body().replace("`untouched`", "`retain-with-exception`"))
        args = [str(path), "--feature-id", "216", "--title", "[F216] Проверить исключение"]
        script = "validate-pr-metadata.py"
    result = subprocess.run([sys.executable, "-I", str(ROOT / "scripts" / script), *args],
                            cwd=tmp_path, capture_output=True, text=True)
    assert result.returncode == 1, result.stdout
    assert "Traceback" not in result.stderr


def test_process_changed_legacy_scan_collects_committed_and_worktree_specs(tmp_path: Path) -> None:
    checker = load_script("check-development-process")
    import subprocess

    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    subprocess.run(["git", "config", "user.email", "test@example.invalid"], cwd=tmp_path, check=True)
    subprocess.run(["git", "config", "user.name", "Process Test"], cwd=tmp_path, check=True)
    committed = tmp_path / "specs" / "001-old" / "spec.md"
    committed.parent.mkdir(parents=True)
    committed.write_text("# Old\n", encoding="utf-8")
    subprocess.run(["git", "add", "specs"], cwd=tmp_path, check=True)
    subprocess.run(["git", "commit", "-qm", "baseline"], cwd=tmp_path, check=True)
    subprocess.run(["git", "branch", "-M", "master"], cwd=tmp_path, check=True)
    subprocess.run(["git", "update-ref", "refs/remotes/origin/master", "HEAD"], cwd=tmp_path, check=True)
    subprocess.run(["git", "checkout", "-qb", "codex/002-process"], cwd=tmp_path, check=True)
    committed.write_text("# Old changed\n", encoding="utf-8")
    untracked = tmp_path / "specs" / "002-new" / "spec.md"
    untracked.parent.mkdir(parents=True)
    untracked.write_text("# New\n", encoding="utf-8")

    assert checker.changed_feature_specs(tmp_path) == [
        Path("specs/001-old/spec.md"),
        Path("specs/002-new/spec.md"),
    ]


def test_single_issue_live_cli_checks_actual_pr_and_run(tmp_path, monkeypatch):
    import sys
    validator = load_script('validate-issue-closeout')
    issue_path = tmp_path / 'issue.json'
    tasks_path = tmp_path / 'tasks.md'
    issue_path.write_text(json.dumps(_closeout_issue(_closeout_comment())))
    tasks_path.write_text('- [X] T001 Проверить (Issue #6337)\n')
    monkeypatch.setattr(sys, 'argv', ['validate-issue-closeout', '--issue-json', str(issue_path),
        '--tasks', str(tasks_path), '--expected-sha', 'a'*40, '--repo', 'yshishenya/graf', '--verify-live'])
    pr = {'mergedAt': '2026-09-08T00:00:00Z', 'state': 'MERGED',
          'headRefOid': 'a'*40, 'body': 'Refs #6337'}
    run = {'conclusion': 'success', 'workflowName': 'governance-fast', 'event': 'pull_request',
           'workflowPath': '.github/workflows/governance-fast.yml', 'pullRequestNumbers': [6383], 'headSha': 'a'*40}
    monkeypatch.setattr(validator, '_github_pr', lambda *_a: pr)
    monkeypatch.setattr(validator, '_github_pr_checks', lambda *_a: {})
    monkeypatch.setattr(validator, '_github_run', lambda *_a: run)
    assert validator.main() == 0
    # An unrelated expected SHA hidden elsewhere in the comment cannot stand in
    # for the actual PR's tested SHA.
    altered = _closeout_comment().replace('Exact source SHA: '+ 'a'*40, 'Exact source SHA: '+ 'b'*40)
    issue_path.write_text(json.dumps(_closeout_issue(altered)))
    sha_index = sys.argv.index('--expected-sha') + 1
    sys.argv[sha_index] = 'b'*40
    assert validator.main() == 1
    sys.argv[sha_index] = 'a'*40
    issue_path.write_text(json.dumps(_closeout_issue(_closeout_comment())))
    pr['state'] = 'OPEN'
    assert validator.main() == 1  # a green run does not prove merge
    pr['state'] = 'MERGED'
    run['headSha'] = 'b'*40
    assert validator.main() == 1
    run['headSha'] = 'a'*40
    run['conclusion'] = 'failure'
    assert validator.main() == 1
    tasks_path.write_text('- [ ] T001 Проверить (Issue #6337)\n')
    monkeypatch.setattr(validator, '_github_run', lambda *_a: (_ for _ in ()).throw(AssertionError('unchecked task reached network')))
    assert validator.main() == 1


def test_single_issue_live_cli_requires_repo(tmp_path, monkeypatch):
    import sys
    import pytest
    validator = load_script('validate-issue-closeout')
    monkeypatch.setattr(sys, 'argv', ['validate-issue-closeout', '--verify-live', '--issue-json', 'issue.json',
        '--tasks', 'tasks.md', '--expected-sha', 'a'*40])
    with pytest.raises(SystemExit) as error:
        validator.main()
    assert error.value.code == 2


def test_installed_workflow_cannot_finish_at_implementation():
    import yaml
    workflow = yaml.safe_load((ROOT / '.specify/workflows/speckit/workflow.yml').read_text())
    steps = workflow['steps']
    commands = [step['command'] for step in steps if 'command' in step]
    assert commands == ['speckit.'+name for name in (
        'specify', 'clarify', 'plan', 'checklist', 'tasks', 'analyze',
        'taskstoissues', 'implement', 'converge', 'taskstoissues')]
    ids = [step['id'] for step in steps]
    assert len(ids) == len(set(ids))
    assert ids.index('validation-release') < ids.index('tracker-closeout') < ids.index('review-closeout')
    assert ids.index('converge') < ids.index('review-convergence') < ids.index('validation-release')
    convergence_gate = next(step for step in steps if step['id'] == 'review-convergence')
    assert convergence_gate['type'] == 'gate' and convergence_gate['on_reject'] == 'abort'
    assert 'taskstoissues → implement' in convergence_gate['message']

    closeout = next(step for step in steps if step['id'] == 'tracker-closeout')
    assert closeout['input']['args'].startswith('closeout:')
    assert '--verify-live' in closeout['input']['args']
    assert steps[-1]['type'] == 'gate' and steps[-1]['on_reject'] == 'abort'
    assert 'tracker pending' in steps[-1]['message']
    skill = (ROOT / '.agents/skills/speckit-taskstoissues/SKILL.md').read_text()
    assert skill.index('## Closeout mode') < skill.index('## Outline')
    assert '--verify-live' in skill and 'This mode creates no new issues' in skill


def test_closeout_requires_current_full_pr_check_set(monkeypatch):
    validator = load_script("validate-issue-closeout")
    issue = _closeout_issue(_closeout_comment())
    monkeypatch.setattr(validator, "_github_pr", lambda *_args: {
        "state": "MERGED", "mergedAt": "2026-09-13T00:00:00Z",
        "headRefOid": "a"*40, "body": "Refs #6337",
    })
    monkeypatch.setattr(validator, "_github_run", lambda *_args: {
        "conclusion": "success", "workflowName": "governance-fast", "headSha": "a"*40,
        "event": "pull_request", "workflowPath": ".github/workflows/governance-fast.yml",
        "pullRequestNumbers": [],
    })
    calls = []
    def checks(*args):
        calls.append(args)
        raise ValueError(proof_error)
    monkeypatch.setattr(validator, "_github_pr_checks", checks)
    for proof_error in ("missing/expired artifact", "code receipt identity mismatch", "stale current PR metadata"):
        calls.clear()
        errors = validator.verify_feature_runs("yshishenya/graf", [issue], "a"*40)
        assert calls == [("yshishenya/graf", 6383, "a"*40, "123")]
        assert any("current complete PR checks" in error for error in errors)

    # Multiple issues share one full proof only for the same PR/head/run.
    monkeypatch.setattr(validator, "_github_pr", lambda *_args: {
        "state": "MERGED", "mergedAt": "2026-09-13T00:00:00Z",
        "headRefOid": "a"*40, "body": "Refs #6337; Refs #6338",
    })
    monkeypatch.setattr(validator, "_github_pr_checks", lambda *args: calls.append(args) or {})
    calls.clear()
    assert validator.verify_feature_runs(
        "yshishenya/graf", [issue, dict(issue, number=6338)], "a"*40,
    ) == []
    assert calls == [("yshishenya/graf", 6383, "a"*40, "123")]
