"""Exercise the lifecycle of the cluster reserved for runtime-role proof."""
import os
import subprocess
from pathlib import Path

import pytest
from sqlalchemy.engine import make_url

from tests.fixtures import postgres_test_database as resources


@pytest.fixture(params=[False, True], ids=["plain", "tls"])
def cluster_attempt(request, tmp_path):
    if request.param:
        return resources.isolated_postgres_cluster.__wrapped__(tls_directory=tmp_path), tmp_path
    return resources.postgres_isolated_cluster_database_url.__wrapped__(), None


@pytest.mark.parametrize("failure", [None, "missing_docker", "start", "start_nonzero", "ready", "deadline", "port", "migration", "body", "cleanup"])
def test_isolated_cluster_cleans_up_every_attempt(monkeypatch, failure, cluster_attempt):
    fixture, tls_directory = cluster_attempt
    monkeypatch.setenv("PGSSLMODE", "require")
    monkeypatch.delenv("PGSSLROOTCERT", raising=False)
    calls, migrated = [], []

    def run(args, **kwargs):
        assert kwargs["timeout"] <= 30
        calls.append(args)
        command = args[1]
        if command == "run" and failure == "missing_docker":
            raise FileNotFoundError("synthetic missing docker")
        if command == "run" and failure == "start":
            raise subprocess.TimeoutExpired(args, 30)
        if command == "logs":
            if failure == "ready":
                raise subprocess.TimeoutExpired(args, 5)
            stdout = "" if failure == "deadline" else "PostgreSQL init process complete; ready for start up."
        elif command == "port":
            stdout = "0.0.0.0:5432" if failure == "port" else "127.0.0.1:49152\n"
        elif command == "container" and failure == "cleanup":
            stdout = next(call[call.index("--name") + 1] for call in calls if call[1] == "run")
        else:
            stdout = ""
        return subprocess.CompletedProcess(args, int((command == "rm" and failure == "cleanup") or (command == "run" and failure == "start_nonzero")), stdout, "")

    def migrate(url):
        if tls_directory is None:
            assert os.environ["PGSSLMODE"] == "require"
            assert "PGSSLROOTCERT" not in os.environ
        else:
            assert os.environ["PGSSLMODE"] == "verify-full"
            assert os.environ["PGSSLROOTCERT"] == str(tls_directory / "ca.crt")
        migrated.append(url)
        if failure == "migration":
            raise RuntimeError("synthetic migration failure")

    monkeypatch.setattr(resources.subprocess, "run", run)
    monkeypatch.setattr(resources, "prepare_schema", migrate)
    if failure == "deadline":
        clock = iter([0, 0, resources.ISOLATED_CLUSTER_READY_DEADLINE_SECONDS])
        monkeypatch.setattr(resources.time, "monotonic", lambda: next(clock))
        monkeypatch.setattr(resources.time, "sleep", lambda _: None)
    if failure in {"missing_docker", "start", "start_nonzero", "ready", "deadline", "port"}:
        with pytest.raises(pytest.fail.Exception):
            next(fixture)
        assert not migrated
    elif failure == "migration":
        with pytest.raises(RuntimeError, match="synthetic migration failure"):
            next(fixture)
    else:
        url = next(fixture)
        assert os.environ["PGSSLMODE"] == "require"
        assert "PGSSLROOTCERT" not in os.environ
        parsed = make_url(url)
        assert parsed.username == "twobrain_rec" and parsed.password
        assert parsed.host == "127.0.0.1" and parsed.port == 49152
        resources._validate_disposable_database_name(parsed.database)
        assert migrated == [url]
        if failure == "body":
            with pytest.raises(RuntimeError, match="synthetic test failure"):
                fixture.throw(RuntimeError("synthetic test failure"))
        elif failure == "cleanup":
            with pytest.raises(pytest.fail.Exception, match="cannot confirm"):
                fixture.close()
        else:
            fixture.close()
    start = next(call for call in calls if call[1] == "run")
    name = start[start.index("--name") + 1]
    assert name.startswith("graf-postgres-test-bootstrap-")
    assert "127.0.0.1::5432" in start and "postgres:17-alpine" in start
    startup = start[start.index("127.0.0.1::5432") + 1:]
    if tls_directory is None:
        assert startup == ["postgres:17-alpine"]
    else:
        assert "--pull=never" in startup
        assert f"type=bind,source={tls_directory},target=/graf-test-certs,readonly" in startup
        assert "/run/graf-tls:rw" in startup
        assert "chmod 0600 /run/graf-tls/server.key" in startup[-1]
        assert "postgres -c ssl=on" in startup[-1]
    assert os.environ["PGSSLMODE"] == "require"
    assert "PGSSLROOTCERT" not in os.environ
    assert [call for call in calls if call[1] == "rm"][-1] == ["docker", "rm", "--force", "--volumes", name]
    assert sum(call[1] == "run" for call in calls) == (2 if failure == "start" else 1)


@pytest.mark.parametrize("case", [
    "transient", "double_timeout", "absent", "present", "remove_timeout", "remove_oserror",
    "lookup_nonzero", "lookup_timeout", "lookup_oserror", "lookup_unexpected",
])
def test_start_timeout_retries_only_after_verified_cleanup(monkeypatch, case, capsys, cluster_attempt):
    fixture, _ = cluster_attempt
    calls, migrations = [], []
    run_count = remove_count = 0
    owned_name = None

    def run(args, **kwargs):
        nonlocal run_count, remove_count, owned_name
        calls.append(args)
        operation = args[1]
        expected_timeout = {
            "rm": resources.ISOLATED_CLUSTER_CLEANUP_TIMEOUT_SECONDS,
            "container": resources.ISOLATED_CLUSTER_CLEANUP_TIMEOUT_SECONDS,
        }.get(operation, resources.ISOLATED_CLUSTER_CALL_TIMEOUT_SECONDS)
        assert kwargs["timeout"] == expected_timeout
        code, stdout = 0, ""
        if operation == "run":
            run_count += 1
            name = args[args.index("--name") + 1]
            owned_name = owned_name or name
            assert name == owned_name
            if run_count == 1 or case == "double_timeout":
                raise subprocess.TimeoutExpired(args, 30, output="private-output", stderr="private-stderr")
        elif operation == "rm":
            remove_count += 1
            assert args == ["docker", "rm", "--force", "--volumes", owned_name]
            if remove_count == 1:
                if case == "remove_timeout":
                    raise subprocess.TimeoutExpired(args, 30, stderr="private-stderr")
                if case == "remove_oserror":
                    raise OSError("private-oserror")
            if case in {"absent", "present", "lookup_nonzero", "lookup_timeout", "lookup_oserror", "lookup_unexpected"}:
                code = 1
        elif operation == "container":
            assert args == ["docker", "container", "ls", "--all", "--filter", f"name=^/{owned_name}$", "--format", "{{.Names}}"]
            if case == "lookup_timeout":
                raise subprocess.TimeoutExpired(args, 5, stderr="private-stderr")
            if case == "lookup_oserror":
                raise OSError("private-oserror")
            code = int(case == "lookup_nonzero")
            stdout = owned_name if case == "present" else "unexpected-value" if case == "lookup_unexpected" else ""
        elif operation == "logs":
            stdout = "PostgreSQL init process complete; ready for start up."
        elif operation == "port":
            stdout = "127.0.0.1:49152\n"
        return subprocess.CompletedProcess(args, code, stdout, "private-stderr")

    monkeypatch.setattr(resources.subprocess, "run", run)
    monkeypatch.setattr(resources, "prepare_schema", migrations.append)
    if case in {"transient", "absent"}:
        url = next(fixture)
        assert migrations == [url]
        fixture.close()
        assert run_count == 2 and remove_count == 2
    else:
        with pytest.raises(pytest.fail.Exception) as failure:
            next(fixture)
        assert not migrations
        assert run_count == (2 if case == "double_timeout" else 1)
        assert remove_count >= 1
        assert "private-" not in str(failure.value)
        error = failure.value
        while error is not None:
            assert not isinstance(error, (subprocess.TimeoutExpired, OSError))
            assert "private-" not in str(error)
            error = error.__context__
    output = capsys.readouterr()
    assert "private-" not in output.out + output.err
    assert not any("POSTGRES_PASSWORD=" in str(call) for call in calls)
    starts = [call for call in calls if call[1] == "run"]
    assert starts == [starts[0]] * run_count


def test_readiness_calls_never_extend_past_the_deadline(monkeypatch):
    """Each docker call is bounded by what is left of the budget, not by the iteration start."""
    clock = {"now": 0.0}
    calls = []

    def run(args, **kwargs):
        command = args[1]
        calls.append((command, clock["now"], kwargs["timeout"]))
        if command in {"logs", "exec"}:
            # A slow but answering daemon: a call takes 6 s, never longer than its timeout.
            clock["now"] += min(6, kwargs["timeout"])
        stdout = "PostgreSQL init process complete; ready for start up." if command == "logs" else ""
        # pg_isready keeps failing, so one iteration issues two calls and the
        # old once-per-iteration timeout would run a late iteration past the deadline.
        return subprocess.CompletedProcess(args, 1 if command == "exec" else 0, stdout, "")

    monkeypatch.setattr(resources.subprocess, "run", run)
    monkeypatch.setattr(resources, "prepare_schema", lambda url: None)
    monkeypatch.setattr(resources.time, "monotonic", lambda: clock["now"])
    monkeypatch.setattr(resources.time, "sleep", lambda seconds: clock.__setitem__("now", clock["now"] + seconds))
    fixture = resources.postgres_isolated_cluster_database_url.__wrapped__()
    with pytest.raises(pytest.fail.Exception, match="did not become ready"):
        next(fixture)
    readiness = [call for call in calls if call[0] in {"logs", "exec"}]
    assert len(readiness) > 6
    deadline = resources.ISOLATED_CLUSTER_READY_DEADLINE_SECONDS
    for command, started, timeout in readiness:
        assert 0 < timeout <= resources.ISOLATED_CLUSTER_CALL_TIMEOUT_SECONDS
        assert started + timeout <= deadline, (command, started, timeout)
    assert [call[0] for call in calls][-1] == "rm"


def test_expired_start_budget_never_retries_after_cleanup(monkeypatch):
    clock = [0.0]
    operations = []

    def run(args, **kwargs):
        operations.append(args[1])
        if args[1] == "run":
            clock[0] = resources.ISOLATED_CLUSTER_READY_DEADLINE_SECONDS
            raise subprocess.TimeoutExpired(args, kwargs["timeout"])
        assert args[1] == "rm"
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(resources.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(resources.subprocess, "run", run)
    with pytest.raises(pytest.fail.Exception, match="did not become ready .*stage=start"):
        next(resources.postgres_isolated_cluster_database_url.__wrapped__())
    assert operations == ["run", "rm"]


def test_container_name_helper_names_the_container_the_fixture_started(monkeypatch):
    started = []

    def run(args, **kwargs):
        command = args[1]
        if command == "run":
            started.append(args[args.index("--name") + 1])
        stdout = {
            "logs": "PostgreSQL init process complete; ready for start up.",
            "port": "127.0.0.1:49152\n",
        }.get(command, "")
        return subprocess.CompletedProcess(args, 0, stdout, "")

    monkeypatch.setattr(resources.subprocess, "run", run)
    monkeypatch.setattr(resources, "prepare_schema", lambda url: None)
    fixture = resources.postgres_isolated_cluster_database_url.__wrapped__()
    url = next(fixture)
    try:
        assert started == [resources.isolated_cluster_container_name(url)]
    finally:
        fixture.close()
    for foreign in (
        "postgresql+asyncpg://u:p@127.0.0.1:5432/postgres",
        "postgresql+asyncpg://u:p@127.0.0.1:5432/" + "a" * 32,
        "postgresql+asyncpg://u:p@127.0.0.1:5432/twobrain_rec_test_not-a-uuid",
        "postgresql+asyncpg://u:p@127.0.0.1:5432",
    ):
        with pytest.raises(pytest.fail.Exception):
            resources.isolated_cluster_container_name(foreign)


def test_collecting_bootstrap_proof_does_not_start_docker(tmp_path):
    server = Path(__file__).resolve().parents[2]
    calls = tmp_path / "docker-calls"
    docker = tmp_path / "docker"
    docker.write_text('#!/bin/sh\nprintf called >> "$DOCKER_CALLS"\nexit 79\n')
    docker.chmod(0o755)
    result = subprocess.run(
        ["uv", "run", "--frozen", "--extra", "dev", "pytest", "--collect-only", "-q",
         "tests/integration/test_playback_normalization_postgres.py::"
         "test_runtime_role_bootstrap_is_idempotent_and_verifies_privileges"],
        cwd=server, env={**os.environ, "PATH": str(tmp_path) + os.pathsep + os.environ["PATH"],
                         "DOCKER_CALLS": str(calls)},
        capture_output=True, text=True, timeout=30, check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert not calls.exists()
