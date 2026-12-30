from __future__ import annotations

import importlib.util
import json
import subprocess
from pathlib import Path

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
    assert validator.ci_evidence(dict(evidence, started_at="2026-08-31T00:00:00Z", finished_at="2026-08-31T00:00:00Z")) == []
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
