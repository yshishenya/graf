import os
import subprocess
from pathlib import Path

import pytest

from tests.fixtures.deployment import smoke_evidence_record
from twobrain_rec_server.deployment import PlaybackNormalizationDeploymentEvidence

NORMALIZATION_GATE_FIELDS = (
    "migration_0022_result",
    "image_capability_result",
    "profile_contract_result",
    "media_worker_result",
    "automatic_retry_result",
    "backfill_inventory_result",
    "range_playback_result",
    "cleanup_result",
    "forbidden_metadata_result",
)

LEGACY_STORAGE_RECOVERY = """
storage_recovery_start_mode=legacy
image_attempt="$PWD/.fixture-release-attempt"
storage_recovery_release_state() { echo legacy; }
"""


def _normalization_gate_payload(**overrides: str) -> dict[str, str]:
    payload = {field: "pass" for field in NORMALIZATION_GATE_FIELDS}
    payload.update(
        {
            "readiness_state": "ready",
            "runtime_sha": "candidate-sha",
            "profile_version": "review_m4a_aac_lc_48k_mono_64k_v1",
            "validation_version": "playback_validator_v1",
        }
    )
    payload.update(overrides)
    return payload


@pytest.mark.parametrize(
    "overrides",
    [
        {"restore_or_rollback_rehearsal_result": "blocked"},
        {"cleanup_result": "blocked"},
        {"log_redaction_result": "failed"},
        {"no_forbidden_side_effects_result": "failed"},
    ],
)
def test_blocked_deployment_gates_prevent_infra_smoke_ready(overrides: dict[str, str]) -> None:
    payload = {
        "readiness_verdict": "infra_smoke_ready",
        **overrides,
    }

    with pytest.raises(ValueError):
        smoke_evidence_record(**payload)


def test_normalization_deployment_ready_requires_every_feature_gate() -> None:
    evidence = PlaybackNormalizationDeploymentEvidence(**_normalization_gate_payload())

    assert evidence.readiness_state == "ready"
    assert evidence.scope == "playback_normalization_capability"


@pytest.mark.parametrize("gate", NORMALIZATION_GATE_FIELDS)
def test_normalization_deployment_ready_rejects_any_non_pass_gate(gate: str) -> None:
    with pytest.raises(ValueError, match=gate):
        PlaybackNormalizationDeploymentEvidence(**_normalization_gate_payload(**{gate: "blocked"}))


def test_remote_deploy_script_declares_and_executes_all_normalization_gates() -> None:
    repo_root = Path(__file__).parents[4]
    wrapper = (repo_root / "infra/scripts/cd-remote.sh").read_text()
    runtime = (repo_root / "infra/scripts/cd-remote-runtime.sh").read_text()
    gitignore = (repo_root / ".gitignore").read_text().splitlines()

    for token in (
        "migration_head",
        "runtime_db_role_bootstrap",
        "runtime_database_identity",
        "runtime_service_secret_permissions",
        "temporal_readiness",
        "processing_worker_readiness",
        "image_capability",
        "profile_contract",
        "media_worker",
        "automatic_retry",
        "backfill_inventory",
        "range_playback",
        "normalization_cleanup",
    ):
        assert token in wrapper + runtime
    assert (
        'bash infra/scripts/cd-remote-runtime.sh "$branch" "$expected_sha" "$previous_sha"'
        in wrapper
    )
    assert "/usr/bin/flock -n 9" in wrapper
    assert 'deploy_lock="$(git rev-parse --git-path twobrain-rec-deploy.lock)"' in wrapper
    assert 'grep -v -F -x "?? twobrain-rec-deploy.lock"' in wrapper
    assert "/twobrain-rec-deploy.lock" in gitignore
    assert wrapper.index("/usr/bin/flock -n 9") < wrapper.index(
        'previous_sha="$(git rev-parse HEAD)"'
    )
    assert "rec-media-worker" in runtime
    assert "twobrain_rec_app" in runtime
    assert (
        "for role_name in twobrain_rec_app twobrain_rec_media twobrain_rec_maintenance" in runtime
    )
    assert "twobrain_rec_media" in runtime
    assert "scheduler_function_access=denied" in runtime
    assert "scheduler_function_access=allowed" in runtime
    assert "media_worker_network_boundary_failed" in runtime
    assert "no-new-privileges:true" in runtime
    assert "HostConfig.GroupAdd" in runtime
    dry_run_steps = next(line for line in wrapper.splitlines() if line.startswith("steps="))
    assert "runtime_secret_group" in dry_run_steps
    assert 'export TWOBRAIN_LANGFUSE_RELEASE="$expected_sha"' in runtime
    assert runtime.count('export TWOBRAIN_LANGFUSE_RELEASE="$previous_sha"') == 2


def test_production_runtime_cannot_be_called_without_master_release_gate() -> None:
    wrapper = (Path(__file__).parents[4] / "infra/scripts/cd-remote.sh").read_text()
    runtime = (Path(__file__).parents[4] / "infra/scripts/cd-remote-runtime.sh").read_text()

    assert 'if [[ ( "$MODE" == "execute" || "$MODE" == "prepare-images" ) && "$BRANCH" != "master" ]]' in wrapper
    # The branch gate must still cover the production execute mode alone.
    assert '"$MODE" == "execute"' in wrapper
    assert 'remote_branch="$(git branch --show-current)"' in wrapper
    assert "TWOBRAIN_PRODUCTION_RELEASE_GATE=1" in wrapper
    assert 'if [[ "$branch" != "master" ]]' in runtime
    assert "TWOBRAIN_PRODUCTION_RELEASE_GATE:-" in runtime
    assert "TWOBRAIN_PRODUCTION_RELEASE_LOCK_HELD:-0" in runtime
    assert "reason=production_runtime_requires_release_gate" in runtime
    assert "reason=production_runtime_sha_mismatch" in runtime


def test_production_migration_entrypoint_requires_release_gate() -> None:
    repo_root = Path(__file__).parents[4]
    script = repo_root / "apps/server/scripts/run_production_migration.sh"
    blocked = subprocess.run(
        ["sh", str(script), "true"],
        check=False,
        capture_output=True,
        text=True,
        env={**os.environ, "TWOBRAIN_ENV": "production"},
    )
    allowed = subprocess.run(
        ["sh", str(script), "true"],
        check=False,
        capture_output=True,
        text=True,
        env={**os.environ, "TWOBRAIN_ENV": "production", "TWOBRAIN_PRODUCTION_RELEASE_GATE": "1"},
    )

    assert blocked.returncode == 1
    assert "reason=production_migration_requires_release_gate" in blocked.stdout
    assert allowed.returncode == 0
    compose = (repo_root / "infra/docker-compose.yml").read_text()
    assert 'entrypoint: ["sh", "/app/scripts/run_production_migration.sh"]' in compose


def test_remote_deploy_secures_runtime_secrets_for_private_runtime_group(
    tmp_path: Path,
) -> None:
    runtime = (Path(__file__).parents[4] / "infra/scripts/cd-remote-runtime.sh").read_text()
    helper_start = runtime.index("validate_runtime_secret_group()")
    helper_end = runtime.index("cleanup_runtime_files()", helper_start)
    helper_source = runtime[helper_start:helper_end]
    secret_path = tmp_path / "generated-secret"
    secret_path.write_text("non-sensitive-fixture\n", encoding="utf-8")
    secret_path.chmod(0o600)

    fixture_script = f"""
set -euo pipefail
runtime_secret_gid=1001
{helper_source}
id() {{
  case "$1" in
    -g) printf '1001\\n' ;;
    -u) printf '1001\\n' ;;
    -un) printf 'yan\\n' ;;
    *) return 2 ;;
  esac
}}
getent() {{
  case "$1" in
    group) printf 'yan:x:1001:\\n' ;;
    passwd) printf 'yan:x:1001:1001::/home/yan:/bin/bash\\n' ;;
    *) return 2 ;;
  esac
}}
chgrp() {{ [[ "$1" == "1001" && "$2" == "--" && "$3" == {str(secret_path)!r} ]]; }}
chmod() {{ [[ "$1" == "640" && "$2" == "--" && "$3" == {str(secret_path)!r} ]]; }}
ls() {{ printf '%s\n' '-rw-r----- 1 1001 1001 22 Jul 16 00:00 fixture'; }}
stat() {{
  if [[ "$2" == "%u:%h" ]]; then
    printf '1001:1\\n'
  else
    printf '1001:1001:640:1\\n'
  fi
}}
validate_runtime_secret_group
secure_runtime_secret_file {str(secret_path)!r}
printf 'runtime_secret_private_group_result=pass\\n'
"""
    result = subprocess.run(
        ["bash", "-c", fixture_script],
        check=False,
        capture_output=True,
        text=True,
        env={**os.environ},
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "runtime_secret_private_group_result=pass\n"
    validate_call = runtime.index("if ! validate_runtime_secret_group; then")
    ensure_call = runtime.index("ensure_generated_secret \\")
    assert validate_call < ensure_call < runtime.index("backup_output=")
    assert 'export TWOBRAIN_RUNTIME_SECRET_GID="$runtime_secret_gid"' in runtime
    service_secret_call = runtime.index("for runtime_service_secret in \\")
    assert validate_call < service_secret_call < ensure_call
    for secret_variable in (
        "GRAF_CREDENTIAL_ENCRYPTION_KEY_SECRET_FILE",
        "TWOBRAIN_WEB_CSRF_SECRET_FILE",
        "TWOBRAIN_POSTAL_API_SECRET_FILE",
        "TWOBRAIN_YANDEX_CLIENT_SECRET_FILE",
        "TWOBRAIN_VK_CLIENT_SECRET_FILE",
        "TWOBRAIN_SUPPORT_INCIDENT_GITHUB_TOKEN_FILE",
        "TWOBRAIN_LANGFUSE_PUBLIC_KEY_SECRET_FILE",
        "TWOBRAIN_LANGFUSE_SECRET_KEY_SECRET_FILE",
        "TWOBRAIN_MEDIASCRIBE_API_KEY_FILE",
        "TWOBRAIN_MINIO_API_ACCESS_KEY_FILE",
        "TWOBRAIN_MINIO_API_SECRET_KEY_FILE",
        "TWOBRAIN_SMOKE_CREDENTIAL_FILE",
        "TWOBRAIN_POSTGRES_PASSWORD_FILE",
        "TWOBRAIN_MINIO_ROOT_USER_FILE",
        "TWOBRAIN_MINIO_ROOT_PASSWORD_FILE",
    ):
        assert secret_variable in runtime[service_secret_call:ensure_call]
    assert "runtime_service_secret_permissions_result=pass" in runtime
    litellm_gate = runtime.index('litellm_secret_file="${TWOBRAIN_LITELLM_API_KEY_SECRET_FILE:-}"')
    assert service_secret_call < litellm_gate < ensure_call
    assert '"${TWOBRAIN_OUTCOME_GENERATION_ENABLED:-false}" == "true"' in runtime
    assert '"${TWOBRAIN_PROMPT_OPTIMIZATION_ENABLED:-false}" == "true"' in runtime
    assert "reason=litellm_secret_permissions_invalid" in runtime[litellm_gate:ensure_call]
    assert "litellm_secret_permissions_result=pass" in runtime[litellm_gate:ensure_call]


@pytest.mark.parametrize(
    ("runtime_gid", "current_gid", "group_record", "passwd_records"),
    [
        ("999", "999", "fixture:x:999:", "fixture:x:999:999::/:/bin/false\n"),
        ("1001", "2000", "yan:x:1001:", "yan:x:1001:1001::/:/bin/false\n"),
        ("1001", "1001", "yan:x:1001:other", "yan:x:1001:1001::/:/bin/false\n"),
        (
            "1001",
            "1001",
            "yan:x:1001:",
            "yan:x:1001:1001::/:/bin/false\nother:x:1002:1001::/:/bin/false\n",
        ),
        ("not-a-gid", "1001", "yan:x:1001:", "yan:x:1001:1001::/:/bin/false\n"),
    ],
)
def test_remote_deploy_rejects_non_private_runtime_secret_group(
    runtime_gid: str,
    current_gid: str,
    group_record: str,
    passwd_records: str,
) -> None:
    runtime = (Path(__file__).parents[4] / "infra/scripts/cd-remote-runtime.sh").read_text()
    helper_start = runtime.index("validate_runtime_secret_group()")
    helper_end = runtime.index("secure_runtime_secret_file()", helper_start)
    helper_source = runtime[helper_start:helper_end]
    fixture_script = f"""
set -euo pipefail
runtime_secret_gid="$FIXTURE_RUNTIME_GID"
{helper_source}
id() {{
  case "$1" in
    -g) printf '%s\\n' "$FIXTURE_CURRENT_GID" ;;
    -un) printf 'yan\\n' ;;
    *) return 2 ;;
  esac
}}
getent() {{
  case "$1" in
    group) printf '%s\\n' "$FIXTURE_GROUP_RECORD" ;;
    passwd) printf '%s' "$FIXTURE_PASSWD_RECORDS" ;;
    *) return 2 ;;
  esac
}}
if validate_runtime_secret_group; then
  printf 'runtime_secret_group_result=unsafe_accept\\n'
  exit 1
fi
printf 'runtime_secret_group_result=blocked\\n'
"""
    result = subprocess.run(
        ["bash", "-c", fixture_script],
        check=False,
        capture_output=True,
        text=True,
        env={
            **os.environ,
            "FIXTURE_RUNTIME_GID": runtime_gid,
            "FIXTURE_CURRENT_GID": current_gid,
            "FIXTURE_GROUP_RECORD": group_record,
            "FIXTURE_PASSWD_RECORDS": passwd_records,
        },
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "runtime_secret_group_result=blocked\n"


def test_remote_deploy_rejects_unsafe_secret_inode_before_permission_change(
    tmp_path: Path,
) -> None:
    runtime = (Path(__file__).parents[4] / "infra/scripts/cd-remote-runtime.sh").read_text()
    helper_start = runtime.index("secure_runtime_secret_file()")
    helper_end = runtime.index("ensure_generated_secret()", helper_start)
    helper_source = runtime[helper_start:helper_end]
    secret_path = tmp_path / "linked-secret"
    secret_path.write_text("non-sensitive-fixture\n", encoding="utf-8")
    fixture_script = f"""
set -euo pipefail
runtime_secret_gid=1001
{helper_source}
id() {{ printf '1001\\n'; }}
stat() {{ printf '1001:2\\n'; }}
chgrp() {{ printf 'unsafe_mutation=chgrp\\n'; }}
chmod() {{ printf 'unsafe_mutation=chmod\\n'; }}
if secure_runtime_secret_file {str(secret_path)!r}; then
  printf 'unsafe_inode_result=accepted\\n'
  exit 1
fi
printf 'unsafe_inode_result=blocked\\n'
"""
    result = subprocess.run(
        ["bash", "-c", fixture_script],
        check=False,
        capture_output=True,
        text=True,
        env={**os.environ},
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "unsafe_inode_result=blocked\n"


def test_remote_deploy_rejects_secret_with_extended_acl_before_permission_change(
    tmp_path: Path,
) -> None:
    runtime = (Path(__file__).parents[4] / "infra/scripts/cd-remote-runtime.sh").read_text()
    helper_start = runtime.index("secure_runtime_secret_file()")
    helper_end = runtime.index("ensure_generated_secret()", helper_start)
    helper_source = runtime[helper_start:helper_end]
    secret_path = tmp_path / "acl-secret"
    secret_path.write_text("non-sensitive-fixture\n", encoding="utf-8")
    fixture_script = f"""
set -euo pipefail
runtime_secret_gid=1001
{helper_source}
id() {{ printf '1001\n'; }}
stat() {{ printf '1001:1\n'; }}
ls() {{ printf '%s\n' '-rw-r-----+ 1 1001 1001 22 Jul 16 00:00 fixture'; }}
chgrp() {{ printf 'unsafe_mutation=chgrp\n'; }}
chmod() {{ printf 'unsafe_mutation=chmod\n'; }}
if secure_runtime_secret_file {str(secret_path)!r}; then
  printf 'extended_acl_result=accepted\n'
  exit 1
fi
printf 'extended_acl_result=blocked\n'
"""
    result = subprocess.run(
        ["bash", "-c", fixture_script],
        check=False,
        capture_output=True,
        text=True,
        env={**os.environ},
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "extended_acl_result=blocked\n"


@pytest.mark.parametrize(("helper_status", "recovery_mode", "recovery_exit"), [
    (0, "legacy", 0), (0, "reconciled", 0), (0, "unknown", 0), (0, "legacy", 23), (1, "legacy", 0),
])
def test_remote_deploy_resolves_prepared_media_id_without_existing_container(
    helper_status: int, recovery_mode: str, recovery_exit: int,
) -> None:
    runtime = (Path(__file__).parents[4] / "infra/scripts/cd-remote-runtime.sh").read_text()
    gate_start = runtime.index('media_image="$(')
    gate_end = runtime.index("expected_schema_head=", gate_start)
    image_gate = runtime[gate_start:gate_end]
    fixture_script = f"""
set -euo pipefail
image_helper=/private-attempt/release-images.py
python3() {{
  [[ "$*" == "/private-attempt/release-images.py image candidate rec-media-worker" ]] || return 9
  [[ "$HELPER_STATUS" == "0" ]] || return 1
  printf 'sha256:fixture\\n'
}}
storage_recovery_release_state() {{
  [[ "$media_image" == "sha256:fixture" ]] || return 9
  printf '%s\\n' "$RECOVERY_MODE"
  return "$RECOVERY_EXIT"
}}
{image_gate}
[[ "$media_image" == "sha256:fixture" ]]
""".replace("{{", "{{").replace("}}", "}}")
    result = subprocess.run(
        ["bash", "-c", fixture_script],
        capture_output=True,
        text=True,
        env={
            **os.environ, "HELPER_STATUS": str(helper_status), "RECOVERY_MODE": recovery_mode,
            "RECOVERY_EXIT": str(recovery_exit),
        },
    )
    recovery_blocked = not helper_status and (recovery_exit or recovery_mode not in {"legacy", "reconciled"})
    assert result.returncode == int(bool(helper_status or recovery_blocked)), result.stderr
    assert ("reason=storage_recovery_binding_unverified" in result.stdout) == bool(recovery_blocked)
    assert '"${compose[@]}" images -q rec-media-worker' not in runtime


def test_remote_deploy_rollback_never_deletes_099_truth_to_reach_old_code() -> None:
    from pathlib import Path

    runtime = (Path(__file__).parents[4] / "infra/scripts/cd-remote-runtime.sh").read_text()

    assert "delete from playback_normalization" not in runtime.lower()
    assert "delete from track_artifacts" not in runtime.lower()
    assert "mc find" not in runtime
    assert '"$truth_count" == "0"' in runtime
    assert '"$dispatch_opened" == "0"' in runtime
    assert "rollback_target=compatibility_099" in runtime
    assert "legacy_playback_guard_retained=true" in runtime
    assert "verify_api_dispatch_gate false false" in runtime
    compatibility_start = runtime.index("restore_compatibility_runtime()")
    compatibility_end = runtime.index("restore_previous_runtime()", compatibility_start)
    compatibility_block = runtime[compatibility_start:compatibility_end]
    assert "rec-temporal rec-processing-worker rec-api" in compatibility_block
    assert "verify_processing_runtime_health" in compatibility_block
    assert compatibility_block.index(
        "verify_processing_runtime_health"
    ) < compatibility_block.index('echo "rollback_result=pass"')
    fallback_start = runtime.index("restore_previous_safe_processing_runtime()")
    fallback_end = runtime.index("restore_previous_runtime()", fallback_start)
    fallback_block = runtime[fallback_start:fallback_end]
    assert 'git reset --hard "$previous_sha"' in fallback_block
    assert (
        'docker network disconnect twobrain-rec-media-private "$temporal_container"'
        in fallback_block
    )
    assert "--task-queue-type-legacy workflow" in runtime
    assert "--task-queue-type-legacy activity" in runtime
    assert "wait_for_previous_processing_pollers" in fallback_block
    assert "verify_api_dispatch_gate false false" in fallback_block
    assert "media_worker_present=false" in fallback_block
    restore_start = runtime.index("restore_previous_runtime()")
    restore_end = runtime.index("rollback_on_exit()", restore_start)
    restore_block = runtime[restore_start:restore_end]
    assert restore_block.index("restore_compatibility_runtime") < restore_block.index(
        "restore_previous_safe_processing_runtime"
    )


def test_remote_rollback_uses_compatibility_runtime_when_legacy_lineage_blocks_downgrade(
    tmp_path: Path,
) -> None:
    runtime = (Path(__file__).parents[4] / "infra/scripts/cd-remote-runtime.sh").read_text()
    restore_start = runtime.index("restore_previous_runtime()")
    restore_end = runtime.index("rollback_on_exit()", restore_start)
    restore_block = runtime[restore_start:restore_end]
    trace_path = tmp_path / "rollback-trace"
    fixture_script = f"""
set -euo pipefail
compose=(compose_stub)
dispatch_opened=0
previous_schema_head=0037_auth_rate_limit_buckets
expected_schema_head=0041_share_account_created_email
backup_reference=fixture-backup
legacy_lineage_rows=1
{LEGACY_STORAGE_RECOVERY}
{restore_block}
feature_truth_count() {{ printf '0\\n'; }}
rollback_feature_database() {{
  printf 'legacy_lineage_rows=%s\\n' "$legacy_lineage_rows" >>"$TRACE_PATH"
  return 1
}}
rollback_feature_storage() {{ printf 'unsafe_storage_rollback\\n' >>"$TRACE_PATH"; return 0; }}
restore_previous_services() {{ printf 'unsafe_previous_checkout\\n' >>"$TRACE_PATH"; return 0; }}
restore_compatibility_runtime() {{
  printf 'compatibility_runtime_started\\n' >>"$TRACE_PATH"
  return 0
}}
compose_stub() {{
  case "$1:${{2:-}}:${{3:-}}" in
    ps:-q:rec-media-worker) return 0 ;;
    stop:*) return 0 ;;
    exec:-T:rec-postgres) printf '%s\\n' "$expected_schema_head" ;;
    *) return 2 ;;
  esac
}}
restore_previous_runtime
"""
    result = subprocess.run(
        ["bash", "-c", fixture_script],
        check=False,
        capture_output=True,
        text=True,
        env={**os.environ, "TRACE_PATH": str(trace_path)},
    )

    assert result.returncode == 0, result.stderr
    trace = trace_path.read_text()
    assert "legacy_lineage_rows=1" in trace
    assert "rollback_database_downgrade=blocked" in result.stdout
    assert "compatibility_runtime_started" in trace
    assert "unsafe_storage_rollback" not in trace
    assert "unsafe_previous_checkout" not in trace


@pytest.mark.parametrize(
    ("failure_stage", "database_status", "compatibility_status"),
    [
        ("downgrade", 17, 0),
        ("query", 18, 0),
        ("drop", 19, 0),
        ("downgrade", 17, 1),
        ("none", 0, 0),
    ],
)
def test_database_rollback_propagates_command_errors_in_conditional_context(
    tmp_path: Path,
    failure_stage: str,
    database_status: int,
    compatibility_status: int,
) -> None:
    runtime = (Path(__file__).parents[4] / "infra/scripts/cd-remote-runtime.sh").read_text()
    database_source = runtime[
        runtime.index("rollback_feature_database()") : runtime.index("feature_truth_count()")
    ]
    restore_source = runtime[
        runtime.index("restore_previous_runtime()") : runtime.index("rollback_on_exit()")
    ]
    trace_path = tmp_path / "rollback-trace"
    fixture_script = f"""
set -uo pipefail
set +e
compose=(compose_stub)
dispatch_opened=0
previous_schema_head=fixture_previous
expected_schema_head=0108_public_consent
previous_sha=fixture_previous_sha
backup_reference=fixture_backup
{LEGACY_STORAGE_RECOVERY}
{database_source}
{restore_source}
feature_truth_count() {{ printf '0\\n'; }}
rollback_feature_storage() {{ printf 'storage\\n' >>"$TRACE_PATH"; }}
restore_previous_services() {{ printf 'previous\\n' >>"$TRACE_PATH"; }}
restore_compatibility_runtime() {{
  printf 'compatibility\\n' >>"$TRACE_PATH"
  return "$COMPATIBILITY_STATUS"
}}
compose_stub() {{
  case "$1:${{2:-}}:${{3:-}}" in
    run:*)
      printf 'downgrade\\n' >>"$TRACE_PATH"
      [[ "$FAILURE_STAGE" != downgrade ]] || return 17 ;;
    ps:-q:rec-media-worker|stop:*) return 0 ;;
    exec:-T:rec-postgres)
      if [[ "$*" == *'select version_num from alembic_version'* ]]; then
        printf '%s\\n' "$expected_schema_head"
      elif [[ "$*" == *'select 1 from pg_roles'* ]]; then
        printf 'query\\n' >>"$TRACE_PATH"
        [[ "$FAILURE_STAGE" != query ]] || return 18
        printf '1\\n'
      else
        cat >/dev/null
        printf 'drop\\n' >>"$TRACE_PATH"
        [[ "$FAILURE_STAGE" != drop ]] || return 19
      fi ;;
    *) return 2 ;;
  esac
}}
if rollback_feature_database; then database_status=0; else database_status=$?; fi
printf 'database_status=%s\\n' "$database_status"
: >"$TRACE_PATH"
if restore_previous_runtime; then restore_status=0; else restore_status=$?; fi
printf 'restore_status=%s\\n' "$restore_status"
"""
    result = subprocess.run(
        ["bash", "-c", fixture_script],
        check=False,
        capture_output=True,
        text=True,
        env={
            **os.environ,
            "TRACE_PATH": str(trace_path),
            "FAILURE_STAGE": failure_stage,
            "COMPATIBILITY_STATUS": str(compatibility_status),
        },
    )

    assert result.returncode == 0, result.stderr
    assert f"database_status={database_status}\n" in result.stdout
    trace = trace_path.read_text().splitlines()
    if failure_stage == "none":
        assert trace == ["downgrade", *(["query", "drop"] * 3), "storage", "previous"]
        assert "rollback_database_downgrade=blocked" not in result.stdout
        assert "rollback_target=raw_pre_099_without_feature_truth" in result.stdout
        assert "restore_status=0\n" in result.stdout
    else:
        operations = ["downgrade", "query", "drop"]
        assert trace == operations[: operations.index(failure_stage) + 1] + ["compatibility"]
        assert "rollback_database_downgrade=blocked" in result.stdout
        assert f"restore_status={compatibility_status}\n" in result.stdout


def test_remote_rollback_discovers_operations_profile_services() -> None:
    from pathlib import Path

    runtime = (Path(__file__).parents[4] / "infra/scripts/cd-remote-runtime.sh").read_text()

    assert "compose=(docker compose --profile operations -f infra/docker-compose.yml)" in runtime
    assert '"${compose[@]}" config --services' in runtime
    assert "rec-maintenance" in runtime
    assert "maintenance_container" in runtime
    assert "maintenance_restart_count" in runtime
    assert "{{.State.Status}}" in runtime


@pytest.mark.parametrize("prompt_running", [False, True])
def test_previous_safe_processing_fallback_executes_verified_single_network_restore(
    tmp_path: Path,
    prompt_running: bool,
) -> None:
    runtime = (Path(__file__).parents[4] / "infra/scripts/cd-remote-runtime.sh").read_text()
    helper_start = runtime.index("wait_for_previous_temporal_health()")
    helper_end = runtime.index("restore_previous_runtime()", helper_start)
    binding_start = runtime.index("bind_activation_images() {")
    binding_end = runtime.index("\n}\n", binding_start) + 3
    helper_source = runtime[binding_start:binding_end] + runtime[helper_start:helper_end]
    trace_path = tmp_path / "rollback-trace"
    fixture_script = f"""
set -euo pipefail
compose=(compose_stub)
previous_sha=previous-safe-sha
image_attempt=/private-attempt
image_helper=/private-attempt/release-images.py
prompt_worker_was_running="{"prompt-container" if prompt_running else ""}"
images_recovery_verified=0
backup_reference=fixture-backup
previous_schema_head=0023_production_smoke_setup
expected_schema_head=0023_production_smoke_setup
{helper_source}
python3() {{
  [[ "$1" == "$image_helper" && "$2" == "image" && "$3" == "previous" ]] || return 1
  printf 'synthetic-%s\n' "$4"
}}
git() {{
  printf 'git_%s_%s\n' "$1" "$2" >>"$TRACE_PATH"
  [[ "$1" == "reset" && "$2" == "--hard" && "$3" == "$previous_sha" ]]
}}
compose_stub() {{
  case "$1:$2:${{3:-}}" in
    ps:-aq:rec-media-worker)
      printf 'media-container\n'
      ;;
    ps:-q:rec-temporal)
      printf 'temporal-container\n'
      ;;
    ps:-q:rec-processing-worker)
      printf 'processing-container\n'
      ;;
    stop:*)
      printf 'compose_stop_runtime\n' >>"$TRACE_PATH"
      ;;
    up:*)
      [[ "$GRAF_PRODUCT_ACTIVATION_API_IMAGE_ID" == "synthetic-rec-api" ]] || return 1
      [[ "$GRAF_PRODUCT_ACTIVATION_MAINTENANCE_IMAGE_ID" == "synthetic-rec-maintenance" ]] || return 1
      if [[ "$*" == *"rec-temporal"* ]]; then
        printf 'compose_up_previous_temporal\n' >>"$TRACE_PATH"
      elif [[ "$*" == *"rec-processing-worker"* ]]; then
        printf 'compose_up_previous_processing\n' >>"$TRACE_PATH"
      elif [[ "$*" == *"rec-prompt-optimization-worker"* ]]; then
        printf 'compose_up_previous_prompt\n' >>"$TRACE_PATH"
      elif [[ "$*" == *"rec-api"* ]]; then
        printf 'compose_up_previous_api\n' >>"$TRACE_PATH"
      fi
      ;;
    *) return 2 ;;
  esac
}}
docker() {{
  if [[ "$1" == "compose" ]]; then
    [[ "$2 $3 $4 $5 $6 $7" == "--profile operations -f infra/docker-compose.yml -f /private-attempt/previous.json" ]] || return 8
    shift 7
    if [[ "$1" == "up" ]]; then
      [[ "$*" == *"--no-build"* && "$*" == *"--pull never"* ]] || return 9
    fi
    compose_stub "$@"
    return $?
  fi
  case "$1:$2" in
    rm:-f)
      printf 'docker_remove_media\n' >>"$TRACE_PATH"
      ;;
    network:disconnect)
      [[ "$3" == "twobrain-rec-media-private" && "$4" == "temporal-container" ]]
      printf 'docker_disconnect_media_network\n' >>"$TRACE_PATH"
      ;;
    restart:temporal-container)
      printf 'docker_restart_temporal\n' >>"$TRACE_PATH"
      ;;
    inspect:processing-container)
      printf 'previous-worker\n'
      ;;
    exec:temporal-container)
      if [[ "$*" == *"operator cluster health"* ]]; then
        printf 'temporal_cluster_health\n' >>"$TRACE_PATH"
      elif [[ "$*" == *"task-queue-type-legacy workflow"* ]]; then
        printf 'workflow_poller_receipt\n' >>"$TRACE_PATH"
        printf '1@previous-worker\n'
      elif [[ "$*" == *"task-queue-type-legacy activity"* ]]; then
        printf 'activity_poller_receipt\n' >>"$TRACE_PATH"
        printf '1@previous-worker\n'
      else
        return 2
      fi
      ;;
    *) return 2 ;;
  esac
}}
verify_api_dispatch_gate() {{
  [[ "$1" == "false" && "$2" == "false" ]]
  printf 'api_dispatch_closed\n' >>"$TRACE_PATH"
}}
curl() {{ printf 'public_health\n' >>"$TRACE_PATH"; }}
restore_previous_safe_processing_runtime 0023_production_smoke_setup
"""
    result = subprocess.run(
        ["bash", "-c", fixture_script],
        check=False,
        capture_output=True,
        text=True,
        env={**os.environ, "TRACE_PATH": str(trace_path)},
    )

    assert result.returncode == 0, result.stderr
    assert "rollback_result=pass" in result.stdout
    assert "rollback_target=previous_safe_processing_runtime" in result.stdout
    trace = trace_path.read_text()
    for receipt in (
        "git_reset_--hard",
        "docker_disconnect_media_network",
        "docker_restart_temporal",
        "temporal_cluster_health",
        "compose_up_previous_processing",
        "workflow_poller_receipt",
        "activity_poller_receipt",
        "compose_up_previous_api",
        "api_dispatch_closed",
    ):
        assert receipt in trace
    assert ("compose_up_previous_prompt" in trace) is prompt_running
    assert "compose_build_previous" not in trace
    assert trace.index("git_reset_--hard") < trace.index("compose_up_previous_temporal")
    assert trace.index("docker_disconnect_media_network") < trace.index("temporal_cluster_health")
    assert trace.index("activity_poller_receipt") < trace.index("api_dispatch_closed")


def test_previous_sha_fallback_is_forbidden_for_incompatible_schema(
    tmp_path: Path,
) -> None:
    runtime = (Path(__file__).parents[4] / "infra/scripts/cd-remote-runtime.sh").read_text()
    helper_start = runtime.index("restore_previous_runtime()")
    helper_end = runtime.index("rollback_on_exit()", helper_start)
    helper_source = runtime[helper_start:helper_end]
    trace_path = tmp_path / "incompatible-schema-trace"
    fixture_script = f"""
set -euo pipefail
compose=(compose_stub)
dispatch_opened=1
previous_schema_head=0022_previous
expected_schema_head=0023_expected
previous_sha=previous-incompatible-sha
backup_reference=fixture-backup
{LEGACY_STORAGE_RECOVERY}
{helper_source}
compose_stub() {{
  case "$1" in
    ps) return 0 ;;
    stop) return 0 ;;
    exec) printf '0023_expected\n' ;;
    *) return 2 ;;
  esac
}}
feature_truth_count() {{ printf '1\n'; }}
restore_compatibility_runtime() {{
  printf 'rollback_attempt=compatibility_runtime_failed\n'
  return 1
}}
restore_previous_safe_processing_runtime() {{
  printf 'unsafe_previous_fallback_called\n' >>"$TRACE_PATH"
  return 0
}}
restore_previous_runtime
"""
    result = subprocess.run(
        ["bash", "-c", fixture_script],
        check=False,
        capture_output=True,
        text=True,
        env={**os.environ, "TRACE_PATH": str(trace_path)},
    )

    assert result.returncode == 0, result.stderr
    assert "rollback_result=blocked" in result.stdout
    assert "rollback_target=forward_fix_required" in result.stdout
    assert not trace_path.exists()


def test_remote_deploy_rechecks_temporal_and_processing_worker_before_success() -> None:
    runtime = (Path(__file__).parents[4] / "infra/scripts/cd-remote-runtime.sh").read_text()

    final_check = runtime.rindex("if ! verify_processing_runtime_health; then")
    completion = runtime.index("deployment_complete=1", final_check)
    assert final_check < runtime.index("final_temporal_readiness_result=pass", final_check)
    assert final_check < runtime.index("final_processing_worker_readiness_result=pass", final_check)
    assert final_check < completion
    health_helper = runtime[
        runtime.index("verify_processing_runtime_health()") : runtime.index(
            "rollback_feature_storage()"
        )
    ]
    assert "{{.RestartCount}}" in health_helper
    assert "restart_baseline" in health_helper
    assert "twobrain-rec-private" in health_helper
    assert "twobrain-rec-media-private" in health_helper


def test_remote_deploy_turns_signals_into_nonzero_exit_for_rollback_trap() -> None:
    runtime = (Path(__file__).parents[4] / "infra/scripts/cd-remote-runtime.sh").read_text()

    assert "trap rollback_on_exit EXIT" in runtime
    assert "trap 'exit 130' INT" in runtime
    assert "trap 'exit 143' TERM" in runtime


@pytest.mark.parametrize(("stop_exit", "recovery_mode", "seal_exit", "intent_exit", "boundary_exit"), [
    (0, "legacy", 0, 0, 0), (23, "legacy", 0, 0, 0), (0, "reconciled", 0, 0, 0),
    (23, "reconciled", 0, 0, 0), (0, "reconciled", 17, 0, 0),
    (0, "reconciled", 0, 19, 0), (0, "reconciled", 0, 0, 21), (0, "reconciled", 0, 0, 124),
])
def test_remote_deploy_stops_previous_reconciliation_consumers_before_runtime_up(
    tmp_path: Path, stop_exit: int, recovery_mode: str, seal_exit: int, intent_exit: int, boundary_exit: int,
) -> None:
    runtime = (Path(__file__).parents[4] / "infra/scripts/cd-remote-runtime.sh").read_text()
    baseline = runtime.index("\ncapture_processing_runtime_baseline\n")
    end = runtime.index('\nif [[ -n "$prompt_worker_was_running" ]]', baseline)
    trace_path = tmp_path / "queue-transfer-trace"
    fixture_script = """
set -euo pipefail
compose=(compose_stub)
image_helper=fixture-helper
image_attempt_id=fixture-attempt
runtime_release_lock_fd=9
previous_schema_head=fixture_old
expected_schema_head=fixture_new
backup_reference=/fixture-backup
storage_recovery_start_mode="$RECOVERY_MODE"
trap 'printf "exit:%s\\n" "$?" >>"$TRACE_PATH"' EXIT
capture_processing_runtime_baseline() { printf 'baseline\\n' >>"$TRACE_PATH"; }
verify_billing_notification_runtime() { return 0; }
sync_public_download() { printf 'public_download\\n' >>"$TRACE_PATH"; }
compose_stub() {
  if [[ "$1" == "ps" ]]; then return 0; fi
  printf 'compose:%s\\n' "$*" >>"$TRACE_PATH"
  if [[ "$1:$2" == "stop:rec-api" ]]; then
    test "$runtime_mutated" = 1
    if [[ " $* " == *" rec-media-worker "* ]]; then return "$STOP_EXIT"; fi
  fi
}
run_step() { shift; "$@"; }
env() { while [[ "$1" == *=* ]]; do shift; done; "$@"; }
timeout() {
  [[ "$1 $2" == "--kill-after=1s 5s" ]] || return 9
  shift 2
  if [[ "$BOUNDARY_EXIT" == 124 ]]; then
    printf 'boundary-timeout\\n' >>"$TRACE_PATH"
    return 124
  fi
  "$@"
}
python3() {
  if [[ "$2" == "record-start-boundary" ]]; then
    test "$*" = "fixture-helper record-start-boundary --attempt-id fixture-attempt --deployment-lock-fd 9"
    printf 'boundary\\n' >>"$TRACE_PATH"
    return "$BOUNDARY_EXIT"
  fi
  if [[ "$2" == "record-start-intent" ]]; then
    test "$*" = "fixture-helper record-start-intent --attempt-id fixture-attempt --deployment-lock-fd 9"
    printf 'intent\\n' >>"$TRACE_PATH"
    return "$INTENT_EXIT"
  fi
  test "$*" = "fixture-helper forbid-rollback --attempt-id fixture-attempt --previous-schema fixture_old --candidate-schema fixture_new --backup-reference /fixture-backup"
  printf 'seal\\n' >>"$TRACE_PATH"
  return "$SEAL_EXIT"
}
""" + runtime[baseline:end]
    result = subprocess.run(
        ["bash", "-c", fixture_script], check=False, capture_output=True, text=True,
        env={**os.environ, "TRACE_PATH": str(trace_path), "STOP_EXIT": str(stop_exit),
             "RECOVERY_MODE": recovery_mode, "SEAL_EXIT": str(seal_exit), "INTENT_EXIT": str(intent_exit),
             "BOUNDARY_EXIT": str(boundary_exit)},
    )
    trace = trace_path.read_text().splitlines()
    assert result.returncode == (seal_exit or stop_exit or intent_exit or boundary_exit), result.stderr
    prefix = ["baseline", "seal"] if recovery_mode == "reconciled" else ["baseline"]
    if seal_exit:
        assert trace == [*prefix, f"exit:{seal_exit}"]
        return
    if recovery_mode == "reconciled":
        prefix.append("intent")
    if intent_exit:
        assert trace == [*prefix, f"exit:{intent_exit}"]
        return
    prefix.append("compose:stop rec-api rec-processing-worker rec-media-worker rec-maintenance")
    assert trace[:len(prefix)] == prefix
    if stop_exit:
        assert trace == [*prefix, f"exit:{stop_exit}"]
    else:
        prefix.append("public_download")
        if recovery_mode == "reconciled":
            prefix.append("boundary-timeout" if boundary_exit == 124 else "boundary")
        assert trace[:len(prefix)] == prefix
        if boundary_exit:
            assert trace == [*prefix, f"exit:{boundary_exit}"]
        else:
            assert trace[len(prefix)].startswith("compose:up ")
    assert "trap rollback_on_exit EXIT" in runtime
    assert "restore_previous_runtime" in runtime


@pytest.mark.parametrize("stop_exit", [0, 23])
def test_remote_recovery_stops_consumers_before_any_runtime_restore(
    tmp_path: Path, stop_exit: int,
) -> None:
    runtime = (Path(__file__).parents[4] / "infra/scripts/cd-remote-runtime.sh").read_text()
    start = runtime.index("restore_previous_runtime()")
    end = runtime.index("rollback_on_exit()", start)
    trace_path = tmp_path / "recovery-trace"
    fixture_script = """
set -euo pipefail
compose=(compose_stub)
dispatch_opened=0
previous_schema_head=0041_share_account_created_email
expected_schema_head=$previous_schema_head
backup_reference=synthetic
feature_truth_count() { printf '0\\n'; }
restore_compatibility_runtime() { printf 'compatibility\\n' >>"$TRACE_PATH"; }
restore_previous_safe_processing_runtime() { printf 'previous\\n' >>"$TRACE_PATH"; }
compose_stub() {
  case "$1" in
    ps) return 0 ;;
    exec) printf '%s\\n' "$previous_schema_head" ;;
    stop)
      printf 'compose:%s\\n' "$*" >>"$TRACE_PATH"
      case "$*" in *rec-processing-worker*) return "$STOP_EXIT" ;; esac ;;
    *) return 2 ;;
  esac
}
""" + LEGACY_STORAGE_RECOVERY + runtime[start:end] + "\nrestore_previous_runtime\n"
    result = subprocess.run(
        ["bash", "-c", fixture_script], check=False, capture_output=True, text=True,
        env={**os.environ, "TRACE_PATH": str(trace_path), "STOP_EXIT": str(stop_exit)},
    )
    trace = trace_path.read_text().splitlines()
    assert trace[0] == "compose:stop rec-processing-worker rec-maintenance"
    if stop_exit:
        assert result.returncode != 0
        assert trace == [trace[0]]
        assert "rollback_result=blocked" in result.stdout
        assert "rollback_target=forward_fix_required" in result.stdout
    else:
        assert result.returncode == 0, result.stderr
        assert trace[-1] == "compatibility"


@pytest.mark.parametrize(("start_mode", "observed_mode", "probe_exit", "sealed"), [
    ("reconciled", "legacy", 0, False),
    ("legacy", "reconciled", 0, False),
    ("legacy", "legacy", 23, False),
    ("legacy", "", 1, False),
    ("", "legacy", 0, False),
    ("legacy", "legacy", 0, True),
])
def test_storage_recovery_blocks_all_automatic_rollback_mutations(tmp_path, start_mode, observed_mode, probe_exit, sealed):
    runtime = (Path(__file__).parents[4] / "infra/scripts/cd-remote-runtime.sh").read_text()
    start = runtime.index("restore_previous_runtime()")
    end = runtime.index("rollback_on_exit()", start)
    trace = tmp_path / "compose-trace"
    attempt = tmp_path / "attempt"
    attempt.mkdir()
    if sealed:
        (attempt / "no-rollback.json").touch()
    fixture = """
set -euo pipefail
compose=(compose_stub)
storage_recovery_start_mode="$1"
observed_mode="$2"
probe_exit="$3"
trace="$4"
image_attempt="$5"
storage_recovery_release_state() { printf '%s\\n' "$observed_mode"; return "$probe_exit"; }
compose_stub() { printf '%s\\n' "$*" >>"$trace"; }
rollback_feature_database() { echo forbidden_database; }
rollback_feature_storage() { echo forbidden_storage; }
restore_previous_services() { echo forbidden_previous; }
restore_compatibility_runtime() { echo forbidden_compatibility; }
restore_previous_safe_processing_runtime() { echo forbidden_fallback; }
""" + runtime[start:end] + "\nrestore_previous_runtime\n"
    result = subprocess.run(
        ["bash", "-c", fixture, "recovery-test", start_mode, observed_mode, str(probe_exit), str(trace), str(attempt)],
        check=False, capture_output=True, text=True,
    )
    assert result.returncode == 1
    assert "rollback_reason=storage_recovery_compatibility_unverified" in result.stdout
    assert "forbidden" not in result.stdout
    assert trace.read_text().splitlines() == ["stop rec-api rec-processing-worker rec-media-worker rec-maintenance"]


def test_remote_deploy_publishes_and_verifies_the_public_installer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runtime = (Path(__file__).parents[4] / "infra/scripts/cd-remote-runtime.sh").read_text()

    baseline = runtime.index("\ncapture_processing_runtime_baseline\n")
    mutated = runtime.index("\nruntime_mutated=1\n", baseline)
    api_stop = runtime.index('\n"${compose[@]}" stop rec-api', mutated)
    sync = runtime.index("\nsync_public_download\n", api_stop)
    compose_up = runtime.index('"${compose[@]}" up -d', sync)
    smoke = runtime.index("\nverify_public_download\n", compose_up)
    completion = runtime.index("deployment_complete=1", smoke)

    assert baseline < mutated < api_stop < sync < compose_up < smoke < completion
    assert "public_download_source_invalid" in runtime
    assert "public_download_runtime_directory_invalid" in runtime
    assert "public_download_directory_owner_invalid" in runtime
    assert "public_download_target_invalid" in runtime
    assert "public_download_page_unavailable" in runtime
    assert "public_download_link_missing" in runtime
    assert "public_download_cache_contract_mismatch" in runtime
    assert "public_download_sha_mismatch" in runtime
    assert 'cmp "$public_download_target" "$public_download_backup"' in runtime
    assert "public_download_rollback_result=blocked" in runtime
    assert "restore_public_download" in runtime
    rollback = runtime.index("rollback_on_exit()")
    rollback_api_stop = runtime.index('"${compose[@]}" stop rec-api', rollback)
    rollback_restore = runtime.index("\n  if ! restore_public_download; then\n", rollback)
    assert (
        rollback_api_stop
        < rollback_restore
        < runtime.index('elif [[ "$runtime_mutated" == "1" ]]', rollback_restore)
    )

    from hashlib import sha256

    from fastapi.testclient import TestClient
    from starlette.applications import Starlette
    from starlette.routing import Mount

    from twobrain_rec_server.public import templates as public_templates

    cached_dir = tmp_path / "cached-public"
    cached_dir.mkdir()
    cached_package = cached_dir / "graf.pkg"
    cached_package.write_bytes(b"previous-package")
    monkeypatch.setattr(public_templates, "public_static_dir", lambda: str(cached_dir))
    read_bytes = Path.read_bytes
    version_reads = []

    def counted_read(path: Path) -> bytes:
        if path == cached_package:
            version_reads.append(path)
        return read_bytes(path)

    monkeypatch.setattr(Path, "read_bytes", counted_read)
    public_templates._public_static_asset_url.cache_clear()
    try:
        previous_url = public_templates.public_static_asset_url("graf.pkg")
        assert previous_url.endswith(sha256(b"previous-package").hexdigest()[:12])
        assert public_templates.public_static_asset_url("graf.pkg") == previous_url
        assert len(version_reads) == 1
        original_stat = cached_package.stat()
        candidate = cached_dir / "candidate.pkg"
        candidate.write_bytes(b"updated-package!")
        os.utime(candidate, ns=(original_stat.st_atime_ns, original_stat.st_mtime_ns))
        assert candidate.stat().st_size == original_stat.st_size
        candidate.replace(cached_package)
        current_url = public_templates.public_static_asset_url("graf.pkg")
        assert current_url != previous_url
        assert current_url.endswith(sha256(b"updated-package!").hexdigest()[:12])
        app = Starlette(
            routes=[
                Mount(
                    "/static/public",
                    app=public_templates.VersionedPublicStaticFiles(directory=cached_dir),
                )
            ]
        )
        with TestClient(app) as client:
            previous = client.get(previous_url)
            current = client.get(current_url)
        assert previous.content == current.content == b"updated-package!"
        assert previous.headers["cache-control"] == "no-cache"
        assert current.headers["cache-control"] == "public, max-age=31536000, immutable"
        assert len(version_reads) == 2
    finally:
        public_templates._public_static_asset_url.cache_clear()

    helper_start = runtime.index("restore_public_download()")
    helper_end = runtime.index("verify_public_download()", helper_start)
    helper_source = runtime[helper_start:helper_end]
    source = (
        tmp_path / "apps/server/src/twobrain_rec_server/public/static/public/downloads/graf.pkg"
    )
    target = tmp_path / "infra/runtime/public-downloads/graf.pkg"
    source.parent.mkdir(parents=True)
    target.parent.mkdir(parents=True)
    source.write_bytes(b"candidate-package")
    target.write_bytes(b"previous-package")
    fixture_script = f"""
set -euo pipefail
repo_root="$1"
public_download_updated=0
public_download_source=""
public_download_target=""
public_download_backup=""
public_download_temporary=""
{helper_source}
stat() {{ id -u; }}
if [[ "$2" == "write-fail" ]]; then
  install() {{ return 1; }}
  trap restore_public_download EXIT
fi
sync_public_download
cmp "$public_download_target" "$public_download_source"
if [[ "$2" == "exists" ]]; then
  [[ "$(<"$public_download_target")" == "previous-package" ]]
  [[ "$public_download_updated" == "0" && -z "$public_download_backup" ]]
fi
restore_public_download
if [[ "$2" == "exists" ]]; then
  [[ "$(<"$public_download_target")" == "previous-package" ]]
else
  [[ ! -e "$public_download_target" ]]
fi
"""
    result = subprocess.run(
        ["bash", "-c", fixture_script, "bash", str(tmp_path), "exists"],
        check=False,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0, result.stderr
    assert target.read_bytes() == b"previous-package"

    target.unlink()
    result = subprocess.run(
        ["bash", "-c", fixture_script, "bash", str(tmp_path), "absent"],
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    assert not target.exists()

    result = subprocess.run(
        ["bash", "-c", fixture_script, "bash", str(tmp_path), "write-fail"],
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode != 0
    assert not target.exists()
    assert not list(target.parent.glob(".graf.pkg.*"))


@pytest.mark.parametrize(
    "invalid_path",
    [
        "source",
        "runtime",
        "target_dir",
        "target",
        "empty",
        "directory",
        "dangling",
        "runtime_owner",
        "target_owner",
    ],
)
def test_public_installer_sync_rejects_invalid_paths_without_altering_target(
    tmp_path: Path, invalid_path: str
) -> None:
    runtime = (Path(__file__).parents[4] / "infra/scripts/cd-remote-runtime.sh").read_text()
    helper_start = runtime.index("restore_public_download()")
    helper_end = runtime.index("verify_public_download()", helper_start)
    helper_source = runtime[helper_start:helper_end]
    source = (
        tmp_path / "apps/server/src/twobrain_rec_server/public/static/public/downloads/graf.pkg"
    )
    source.parent.mkdir(parents=True)
    source.write_bytes(b"candidate-package")
    outside = tmp_path / "outside"
    outside.mkdir()
    if invalid_path == "runtime":
        (tmp_path / "infra").mkdir()
        (tmp_path / "infra/runtime").symlink_to(outside, target_is_directory=True)
        target = outside / "public-downloads/graf.pkg"
    elif invalid_path == "target_dir":
        (tmp_path / "infra/runtime").mkdir(parents=True)
        (tmp_path / "infra/runtime/public-downloads").symlink_to(outside, target_is_directory=True)
        target = outside / "graf.pkg"
    elif invalid_path == "target":
        target = tmp_path / "infra/runtime/public-downloads/graf.pkg"
        target.parent.mkdir(parents=True)
        target.symlink_to(outside / "graf.pkg")
        (outside / "graf.pkg").write_bytes(b"previous-package")
    elif invalid_path == "source":
        target = tmp_path / "infra/runtime/public-downloads/graf.pkg"
        target.parent.mkdir(parents=True)
        source.unlink()
        source.symlink_to(tmp_path / "candidate.pkg")
        (tmp_path / "candidate.pkg").write_bytes(b"candidate-package")
    else:
        target = tmp_path / "infra/runtime/public-downloads/graf.pkg"
    target.parent.mkdir(parents=True, exist_ok=True)
    if invalid_path == "empty":
        target.touch()
    elif invalid_path == "directory":
        target.mkdir()
    elif invalid_path == "dangling":
        target.symlink_to(outside / "missing.pkg")
    elif invalid_path != "source":
        target.write_bytes(b"previous-package")
    fixture_script = f"""
set -euo pipefail
repo_root="$1"
public_download_updated=0
public_download_source=""
public_download_target=""
public_download_backup=""
public_download_temporary=""
{helper_source}
invalid_path="$2"
stat() {{
  if [[ ( "$invalid_path" == "runtime_owner" && "$4" == "$repo_root/infra/runtime" ) \
    || ( "$invalid_path" == "target_owner" && "$4" == "$repo_root/infra/runtime/public-downloads" ) ]]; then
    printf '99999999\n'
  else id -u; fi
}}
sync_public_download
"""
    result = subprocess.run(
        ["bash", "-c", fixture_script, "bash", str(tmp_path), invalid_path],
        check=False,
        capture_output=True,
        text=True,
    )

    assert result.returncode != 0
    if invalid_path == "directory":
        assert target.is_dir() and not list(target.iterdir())
    elif invalid_path == "dangling":
        assert target.is_symlink() and not target.exists()
    elif invalid_path == "source":
        assert not target.exists()
    else:
        assert target.read_bytes() == (b"" if invalid_path == "empty" else b"previous-package")


def test_public_installer_sync_preserves_existing_target_when_bootstrap_source_is_invalid(
    tmp_path: Path,
) -> None:
    runtime = (Path(__file__).parents[4] / "infra/scripts/cd-remote-runtime.sh").read_text()
    helper_start = runtime.index("restore_public_download()")
    helper_end = runtime.index("verify_public_download()", helper_start)
    helper_source = runtime[helper_start:helper_end]
    source = tmp_path / "apps/server/src/twobrain_rec_server/public/static/public/downloads/graf.pkg"
    target = tmp_path / "infra/runtime/public-downloads/graf.pkg"
    source.parent.mkdir(parents=True)
    target.parent.mkdir(parents=True)
    source.symlink_to(tmp_path / "missing.pkg")
    target.write_bytes(b"published-package")
    fixture_script = f"""
set -euo pipefail
repo_root="$1"
public_download_updated=0
public_download_source=""
public_download_target=""
public_download_backup=""
public_download_temporary=""
{helper_source}
stat() {{ id -u; }}
sync_public_download
[[ "$public_download_source" == "$public_download_target" ]]
[[ "$public_download_updated" == "0" && -z "$public_download_backup" ]]
[[ "$(<"$public_download_target")" == "published-package" ]]
"""
    result = subprocess.run(
        ["bash", "-c", fixture_script, "bash", str(tmp_path)],
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    assert target.read_bytes() == b"published-package"


@pytest.mark.parametrize("served_package", [b"candidate-package", b"other-package"])
def test_public_installer_smoke_checks_live_package_sha(
    tmp_path: Path, served_package: bytes
) -> None:
    runtime = (Path(__file__).parents[4] / "infra/scripts/cd-remote-runtime.sh").read_text()
    helper_start = runtime.index("verify_public_download()")
    helper_end = runtime.index("share_identity_hash_secret_file=", helper_start)
    helper_source = runtime[helper_start:helper_end]
    source = tmp_path / "source.pkg"
    served = tmp_path / "served.pkg"
    source.write_bytes(b"candidate-package")
    served.write_bytes(served_package)
    fixture_script = f"""
set -euo pipefail
public_download_source="$1"
public_download_smoke_directory=""
served_package="$2"
{helper_source}
curl() {{
  local output="" headers="" argument
  for ((index=1; index <= $#; index++)); do
    argument="${{!index}}"
    case "$argument" in
      -o) ((index++)); output="${{!index}}" ;;
      -D) ((index++)); headers="${{!index}}" ;;
    esac
  done
  if [[ "$*" == *graf-appcast.xml* ]]; then
    printf '<?xml version="1.0"?><rss><channel><item><enclosure url="https://fixture.invalid/static/public/downloads/GRAF-2026.08.13.4.zip" length="%s" type="application/octet-stream"/></item></channel></rss>' "$(wc -c <"$served_package" | tr -d ' ')"
    return
  fi
  if [[ -z "$output" ]]; then
    printf '<a href="/static/public/downloads/graf.pkg?v=0123456789ab">download</a>'
    return
  fi
  printf 'HTTP/1.1 200 OK\r\nCache-Control: public, max-age=31536000, immutable\r\n' >"$headers"
  if [[ "$output" == "/dev/null" ]]; then
    printf '200 %s\n' "$(wc -c <"$served_package" | tr -d ' ')"
    return
  fi
  cp "$served_package" "$output"
}}
sha256sum() {{ shasum -a 256 "$1"; }}
TWOBRAIN_PUBLIC_BASE_URL=https://fixture.invalid verify_public_download
"""
    result = subprocess.run(
        ["bash", "-c", fixture_script, "bash", str(source), str(served)],
        check=False,
        capture_output=True,
        text=True,
    )

    if served_package == source.read_bytes():
        assert result.returncode == 0, result.stderr
        assert "public_download_smoke_result=pass" in result.stdout
    else:
        assert result.returncode != 0
        assert "reason=public_download_sha_mismatch" in result.stdout


def test_remote_deploy_scripts_have_valid_bash_syntax() -> None:
    repo_root = Path(__file__).parents[4]
    for script in ("cd-remote.sh", "cd-remote-runtime.sh"):
        result = subprocess.run(
            ["bash", "-n", str(repo_root / "infra/scripts" / script)],
            check=False,
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0, result.stderr


def test_remote_deploy_cleanup_propagates_failure(tmp_path: Path) -> None:
    runtime = (Path(__file__).parents[4] / "infra/scripts/cd-remote-runtime.sh").read_text()
    helper_start = runtime.index("cleanup_runtime_files()")
    helper_end = runtime.index("restore_public_download()", helper_start)
    helper_source = runtime[helper_start:helper_end]
    fixture_script = f"""
set -euo pipefail
public_download_smoke_directory="$1"
{helper_source}
rm() {{ return 1; }}
if cleanup_runtime_files; then exit 1; fi
"""
    result = subprocess.run(
        ["bash", "-c", fixture_script, "bash", str(tmp_path)],
        check=False,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize(("stop_exit", "installer_exit"), [(0, 1), (17, 0)])
def test_failed_installer_restore_or_consumer_stop_blocks_all_restarts(tmp_path: Path, stop_exit, installer_exit) -> None:
    runtime = (Path(__file__).parents[4] / "infra/scripts/cd-remote-runtime.sh").read_text()
    helper_start = runtime.index("rollback_on_exit()")
    helper_end = runtime.index("trap rollback_on_exit EXIT", helper_start)
    helper_source = runtime[helper_start:helper_end]
    trace_path = tmp_path / "rollback-trace"
    fixture_script = f"""
set -euo pipefail
compose=(compose_stub)
runtime_mutated=1
deployment_complete=0
backup_reference=fixture-backup
previous_sha=previous-sha
{helper_source}
compose_stub() {{ printf '%s\n' "$*" >>"$TRACE_PATH"; return "$STOP_EXIT"; }}
restore_public_download() {{ return "$INSTALLER_EXIT"; }}
restore_previous_runtime() {{ printf 'api_restarted\n' >>"$TRACE_PATH"; }}
cleanup_runtime_files() {{ return 0; }}
set +e
false
rollback_on_exit
"""
    result = subprocess.run(
        ["bash", "-c", fixture_script],
        check=False,
        capture_output=True,
        text=True,
        env={**os.environ, "TRACE_PATH": str(trace_path), "STOP_EXIT": str(stop_exit), "INSTALLER_EXIT": str(installer_exit)},
    )

    assert result.returncode != 0
    assert ("public_download_rollback_result=blocked" in result.stdout) is bool(installer_exit)
    assert ("rollback_storage_recovery_stop=failed" in result.stdout) is bool(stop_exit)
    assert "rollback_result=blocked" in result.stdout
    assert trace_path.read_text().splitlines() == ["stop rec-api rec-processing-worker rec-media-worker rec-maintenance"]


def test_remote_deploy_marks_dispatch_open_before_enabling_worker_reconciliation() -> None:
    runtime = (Path(__file__).parents[4] / "infra/scripts/cd-remote-runtime.sh").read_text()
    marker_index = runtime.index("dispatch_opened=1")
    enabled_worker_index = runtime.index(
        "TWOBRAIN_PLAYBACK_NORMALIZATION_AUTOMATIC_DISPATCH_ENABLED=true",
        marker_index,
    )

    assert marker_index < enabled_worker_index


@pytest.mark.parametrize("enabled, checkout, observation, failed_service, expected", [
    ("false", "false", "false", "", 0),
    ("false", "true", "false", "", 1),
    ("false", "false", "true", "", 1),
    ("true", "true", "true", "", 0),
    ("true", "false", "false", "", 0),
    ("true", "true", "true", "rec-api", 1),
    ("true", "true", "true", "rec-processing-worker", 1),
    ("true", "true", "true", "rec-maintenance", 1),
])
@pytest.mark.parametrize("mode", ["run", "exec"])
def test_billing_mail_runtime_gate_checks_every_service_and_fails_closed(
    tmp_path, enabled, checkout, observation, failed_service, expected, mode
):
    runtime = (Path(__file__).parents[4] / "infra/scripts/cd-remote-runtime.sh").read_text()
    start = runtime.index("verify_billing_notification_runtime()")
    helper = runtime[start:runtime.index("verify_processing_runtime_health()", start)]
    script = f"""
set -euo pipefail
compose=(compose_stub)
{helper}
compose_stub() {{
  for arg in "$@"; do
    case "$arg" in
      rec-api|rec-processing-worker|rec-maintenance)
        printf '%s\\n' "$arg" >> "$TRACE_PATH"
        if [[ "$arg" == "$FAILED_SERVICE" ]]; then
          echo 'private-secret-do-not-print'
          echo 'private-key-path-do-not-print' >&2
          return 1
        fi
        ;;
    esac
  done
  echo billing_notification_probe_result=pass
}}
verify_billing_notification_runtime {mode}
"""
    trace = tmp_path / "services"
    result = subprocess.run(["bash", "-c", script], capture_output=True, text=True,
        env={**os.environ, "TWOBRAIN_EMAIL_LOGIN_DELIVERY_ENABLED": enabled,
             "TWOBRAIN_BILLING_CHECKOUT_ENABLED": checkout,
             "TWOBRAIN_BILLING_PROVIDER_OBSERVATION_ENABLED": observation,
             "FAILED_SERVICE": failed_service, "TRACE_PATH": str(trace)})
    assert result.returncode == expected
    assert "private-" not in result.stdout + result.stderr
    if enabled == "false":
        assert not trace.exists()
        assert ("=disabled" in result.stdout) == (expected == 0)
    elif not failed_service:
        assert trace.read_text().splitlines() == ["rec-api", "rec-processing-worker", "rec-maintenance"]
        assert "billing_notification_config_result=pass" in result.stdout
    assert runtime.index("run_step billing_notification_preflight") < runtime.index("runtime_mutated=1")
    assert runtime.index("run_step billing_notification_runtime") < runtime.index("dispatch_opened=1")


@pytest.mark.parametrize("failure", ["none", "production", "production_missing_workspace", "disabled", "missing_key", "empty_key", "network", "settings"])
def test_billing_mail_probe_only_reads_configuration_and_connects(
    monkeypatch, tmp_path, capsys, failure
):
    import socket
    from types import SimpleNamespace

    from twobrain_rec_server import config
    from twobrain_rec_server.auth.email_delivery import PostalEmailLoginClient

    runtime = (Path(__file__).parents[4] / "infra/scripts/cd-remote-runtime.sh").read_text()
    start = runtime.index("verify_billing_notification_runtime()")
    helper = runtime[start:runtime.index("verify_processing_runtime_health()", start)]
    probe = helper.split("python -c '\n", 1)[1].split("\n' 2>/dev/null)", 1)[0]
    key = tmp_path / "synthetic-secret"
    if failure != "missing_key":
        key.write_text("" if failure == "empty_key" else "synthetic-do-not-print")
    settings = SimpleNamespace(email_login_delivery_enabled=failure != "disabled",
        public_base_url="https://graf.example", postal_api_url="http://postal.example:5000",
        postal_api_key_file=key, email_login_from_address="graf@example.invalid",
        email_login_from_name="GRAF", postal_host_header="postal.example",
        postal_request_timeout_seconds=10)
    def get_settings():
        if failure == "settings":
            raise ValueError("synthetic-secret-sensitive-address")
        if failure.startswith("production"):
            from tests.unit.test_config_validation import _production_settings
            return _production_settings(web_runtime_enabled=False,
                email_login_delivery_enabled=True,
                public_base_url="https://rec.2brain.pro",
                postal_api_url="http://postal.example:5000", postal_api_key_file=key,
                email_login_from_address="graf@example.invalid",
                web_login_workspace_id=None if failure == "production_missing_workspace"
                else "20000000-0000-0000-0000-000000000010")
        return settings
    monkeypatch.setattr(config, "get_settings", get_settings)
    connections = []
    def connect(address, timeout):
        connections.append((address, timeout))
        if failure == "network":
            raise OSError("synthetic-secret-sensitive-address")
    from contextlib import contextmanager
    @contextmanager
    def connection(address, timeout):
        connect(address, timeout)
        yield
    monkeypatch.setattr(socket, "create_connection", connection)
    def forbid_send(*args, **kwargs):
        raise AssertionError("readiness must not send")
    monkeypatch.setattr(PostalEmailLoginClient, "_post_message", forbid_send)
    if failure in {"none", "production"}:
        exec(compile(probe, "billing-mail-readiness", "exec"), {})
        assert connections == [(("postal.example", 5000), 5)]
    else:
        with pytest.raises(SystemExit) as error:
            exec(compile(probe, "billing-mail-readiness", "exec"), {})
        assert error.value.code == 1
    output = capsys.readouterr()
    assert output.err == ""
    assert output.out == "billing_notification_probe_result=" + (
        "pass" if failure in {"none", "production"} else "connection" if failure == "network" else "configuration") + "\n"


# --- F307: four post-deploy playback checks ----------------------------------------------------


def _runtime_text() -> str:
    return (Path(__file__).parents[4] / "infra/scripts/cd-remote-runtime.sh").read_text()


def test_post_deploy_checks_replace_required_post_deploy_and_follow_the_deploy_order() -> None:
    runtime = _runtime_text()

    assert "required_post_deploy" not in runtime
    smoke = runtime.index("run_step production_smoke env")
    prepare = runtime.index("post_deploy_checks 50 --prepare")
    dispatch_marker = runtime.index("dispatch_opened=1")
    worker_open = runtime.index("run_step media_worker_dispatch_open")
    # prepared while automatic dispatch is closed; the worker restart recovers the job
    assert smoke < prepare < dispatch_marker < worker_open
    complete = runtime.rindex("deployment_complete=1")
    verify = runtime.index("post_deploy_checks 55 --verify")
    failed_result = runtime.index("deploy_result=pass_with_failed_post_deploy")
    passed_result = runtime.rindex("deploy_result=pass\n")
    assert complete < verify < failed_result < passed_result
    # a failed check exits non-zero after printing, and never reaches the pass summary
    assert runtime[failed_result:passed_result].count("exit 1") == 1
    assert "rollback" not in runtime[verify:passed_result]


def test_post_deploy_cleanup_runs_in_rollback_before_services_are_stopped() -> None:
    runtime = _runtime_text()
    rollback = runtime[
        runtime.index("rollback_on_exit() {") : runtime.index("trap rollback_on_exit EXIT")
    ]

    cleanup = rollback.index("run-post-deploy-playback-checks.sh --cleanup")
    assert rollback.index('"${post_deploy_started:-0}" == "1"') < cleanup
    assert cleanup < rollback.index('"${compose[@]}" stop rec-api')
    assert "post_deploy_started=0" in runtime[: runtime.index("rollback_on_exit() {")]


def _run_report(raw: str, default_reason: str = "check_error") -> subprocess.CompletedProcess[str]:
    runtime = _runtime_text()
    start = runtime.index("post_deploy_steps_re=")
    function = runtime[start : runtime.index("post_deploy_started=1", start)]
    return subprocess.run(
        ["bash", "-c", f'set -euo pipefail\n{function}\npost_deploy_report "$RAW" "$REASON"'],
        env={**os.environ, "RAW": raw, "REASON": default_reason},
        capture_output=True,
        text=True,
        check=False,
    )


_ALL_PASS = (
    "automatic_retry_result=pass\nbackfill_inventory_result=not_applicable\n"
    "backfill_inventory_reason=no_backfill_run_recorded\nrange_playback_result=pass\n"
    "normalization_cleanup_result=pass\npost_deploy_checks_seconds=41\n"
)


def test_post_deploy_report_passes_with_pass_and_not_applicable_only() -> None:
    result = _run_report(_ALL_PASS)

    assert result.returncode == 0
    assert result.stdout.splitlines() == [
        "automatic_retry_result=pass",
        "backfill_inventory_result=not_applicable",
        "backfill_inventory_reason=no_backfill_run_recorded",
        "range_playback_result=pass",
        "normalization_cleanup_result=pass",
        "post_deploy_checks_seconds=41",
        "post_deploy_checks_result=pass",
    ]


@pytest.mark.parametrize(
    ("raw", "expected_line"),
    [
        ("", "automatic_retry_reason=check_error"),  # nothing printed is never a pass
        (
            _ALL_PASS.replace("range_playback_result=pass\n", ""),
            "range_playback_reason=check_error",
        ),
        (
            _ALL_PASS + "range_playback_result=pass\n",
            "range_playback_reason=check_error",
        ),  # repeated
        (
            _ALL_PASS.replace("range_playback_result=pass", "range_playback_result=blocked"),
            "range_playback_reason=check_error",
        ),
        (
            _ALL_PASS + "range_playback_result=garbage\n",
            "range_playback_reason=check_error",
        ),  # a foreign duplicate is not ignored
        (
            _ALL_PASS.replace("range_playback_result=pass", "range_playback_result=not_applicable"),
            "range_playback_reason=check_error",
        ),  # only backfill_inventory may be not_applicable
        (
            _ALL_PASS.replace(
                "range_playback_result=pass",
                "range_playback_result=fail\nrange_playback_reason=unexpected_status",
            ),
            "range_playback_reason=unexpected_status",
        ),
        (
            _ALL_PASS.replace(
                "range_playback_result=pass",
                "range_playback_result=fail\nrange_playback_reason=https://x.example/?sig=1",
            ),
            "range_playback_reason=check_error",
        ),
    ],
)
def test_post_deploy_report_fails_on_missing_repeated_or_free_text_results(
    raw: str, expected_line: str
) -> None:
    result = _run_report(raw)

    assert result.returncode == 1
    assert expected_line in result.stdout.splitlines()
    assert result.stdout.splitlines()[-1] == "post_deploy_checks_result=fail"
    assert "example" not in result.stdout and "sig=" not in result.stdout


def test_post_deploy_report_never_echoes_unknown_lines() -> None:
    result = _run_report(_ALL_PASS + "PRIVATE=meeting transcript text\nAuthorization: Bearer abc\n")

    assert result.returncode == 0
    assert "PRIVATE" not in result.stdout and "Bearer" not in result.stdout


def test_post_deploy_report_uses_timeout_when_the_whole_verify_was_cut() -> None:
    result = _run_report("", "timeout")

    assert result.returncode == 1
    assert result.stdout.count("_reason=timeout") == 4
    assert "check_error" not in result.stdout


def test_post_deploy_report_passes_only_closed_step_facts_through() -> None:
    steps = "post_deploy_failed_steps=seed:1,range:124,cleanup:1"
    result = _run_report(_ALL_PASS + steps + "\npost_deploy_failed_steps=seed:1;rm -rf /\n")

    assert steps in result.stdout.splitlines()
    assert "rm -rf" not in result.stdout


def _run_deploy_block(first: str, last: str, checks_stub: str) -> subprocess.CompletedProcess[str]:
    """Run the real deploy-script text between two markers with `post_deploy_checks` replaced."""
    runtime = _runtime_text()
    report_start = runtime.index("post_deploy_steps_re=")
    report = runtime[report_start : runtime.index("post_deploy_started=1", report_start)]
    begin = runtime.index(first, report_start)
    end = runtime.index(last, begin) + len(last)
    script = (
        "set -euo pipefail\n"
        f"{report}\npost_deploy_checks() {{ {checks_stub}; }}\n"
        "step_timer_start() { :; }\nstep_timer_stop() { :; }\n"
        f"{runtime[begin:end]}\n"
    )
    return subprocess.run(
        ["bash", "-c", script], env=dict(os.environ), capture_output=True, text=True, check=False
    )


_VERIFY_FIRST = "post_deploy_verify_rc=0"
_VERIFY_LAST = 'post_deploy_report "$post_deploy_raw" "$post_deploy_default_reason" || post_deploy_failed=1'


@pytest.mark.parametrize(("code", "reason"), [(124, "timeout"), (137, "timeout"), (2, "check_error")])
def test_a_verify_that_was_cut_or_crashed_gives_every_check_a_closed_reason(
    code: int, reason: str
) -> None:
    result = _run_deploy_block(_VERIFY_FIRST, _VERIFY_LAST, f"return {code}")

    assert result.returncode == 0
    lines = result.stdout.splitlines()
    assert sum(line.endswith(f"_reason={reason}") for line in lines) == 4
    assert lines[-1] == "post_deploy_checks_result=fail"


def test_the_prepare_step_shows_the_cleanup_warning_and_failed_steps_but_nothing_else() -> None:
    result = _run_deploy_block(
        "post_deploy_prepare_rc=0",
        'echo "post_deploy_prepare_result=fail"\nfi\n',
        "printf '%s\\n' post_deploy_cleanup_result=warning "
        "post_deploy_prepare_failed_steps=seed:1 'SECRET=token' post_deploy_prepare_result=fail",
    )

    assert result.returncode == 0
    assert result.stdout.splitlines() == [
        "post_deploy_cleanup_result=warning",
        "post_deploy_prepare_failed_steps=seed:1",
        "post_deploy_prepare_result=fail",
    ]


def test_cd_remote_defaults_to_postgres_only_backup_and_forwards_minio_flag() -> None:
    repo_root = Path(__file__).parents[4]
    script = str(repo_root / "infra/scripts/cd-remote.sh")
    default_env = {k: v for k, v in os.environ.items() if k != "GRAF_DEPLOY_BACKUP_MINIO"}

    default_run = subprocess.run(
        ["bash", script, "--dry-run", "--branch", "master"],
        cwd=repo_root,
        env=default_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert default_run.returncode == 0, default_run.stderr
    assert "backup_scope=postgres_only" in default_run.stdout

    full_run = subprocess.run(
        ["bash", script, "--dry-run", "--branch", "master", "--with-minio-backup"],
        cwd=repo_root,
        env=default_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert full_run.returncode == 0, full_run.stderr
    assert "backup_scope=full" in full_run.stdout


@pytest.mark.parametrize(
    ("backup_minio", "marker_ok", "include_minio_artifact", "expected_rc", "expected_line"),
    [
        ("0", True, False, 0, "backup_scope=postgres_only"),
        ("0", False, False, 1, "reason=backup_marker_invalid"),
        ("1", True, True, 0, "backup_scope=full"),
        ("1", True, False, 1, "reason=minio_backup_artifact_missing"),
    ],
)
def test_remote_deploy_runtime_verifies_backup_scope_and_marker(
    tmp_path: Path,
    backup_minio: str,
    marker_ok: bool,
    include_minio_artifact: bool,
    expected_rc: int,
    expected_line: str,
) -> None:
    runtime = _runtime_text()
    start = runtime.index('backup_mode_flag="--postgres-only"')
    end = runtime.index("prune_old_backups()", start)
    block = runtime[start:end]

    backup_dir = tmp_path / "backups" / "20261219T000000Z"
    backup_dir.mkdir(parents=True)
    (backup_dir / "postgres.dump").write_bytes(b"dump")
    scope = "full" if backup_minio == "1" else "postgres_only"
    if marker_ok:
        (backup_dir / "backup.passed").write_text(
            f"backup_result=pass\nbackup_scope={scope}\nbackup_reference={backup_dir}\n",
            encoding="utf-8",
        )
    if include_minio_artifact:
        (backup_dir / "minio-objects").mkdir()

    fake_scripts = tmp_path / "infra/scripts"
    fake_scripts.mkdir(parents=True)
    fake_backup = fake_scripts / "backup-rec-stack.sh"
    minio_line = (
        f'echo "minio_artifact={backup_dir}/minio-objects/"\n'
        if include_minio_artifact
        else ""
    )
    expected_flag = "--include-minio" if backup_minio == "1" else "--postgres-only"
    fake_backup.write_text(
        "#!/usr/bin/env bash\n"
        f'[[ "$1" == "--execute" && "$2" == "{expected_flag}" ]] || exit 9\n'
        "echo backup_result=pass\n"
        f"echo backup_scope={scope}\n"
        f"echo backup_reference={backup_dir}\n"
        f"echo postgres_artifact={backup_dir}/postgres.dump\n"
        + minio_line,
        encoding="utf-8",
    )
    fake_backup.chmod(0o755)

    fixture = (
        "set -euo pipefail\n"
        'run_step() { shift; "$@"; }\n'
        + block
        + 'echo "verified_scope=$backup_scope"\n'
    )
    result = subprocess.run(
        ["bash", "-c", fixture],
        cwd=tmp_path,
        env={**os.environ, "GRAF_DEPLOY_BACKUP_MINIO": backup_minio},
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == expected_rc, result.stdout + result.stderr
    assert expected_line in result.stdout
