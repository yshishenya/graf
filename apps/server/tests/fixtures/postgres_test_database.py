from __future__ import annotations

import asyncio
import os
import re
import subprocess
import time
from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse
from uuid import uuid4

import asyncpg
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from twobrain_rec_server.config import get_settings
from twobrain_rec_server.db.base import Base

TEST_DATABASE_PREFIX = "twobrain_rec_test_"
TEST_DATABASE_PREFIX_ENV = "GRAF_TEST_DATABASE_PREFIX"
TEST_POSTGRES_ADMIN_URL_ENV = "GRAF_TEST_POSTGRES_ADMIN_URL"
TEST_POSTGRES_MEDIA_PASSWORD_ENV = "GRAF_TEST_POSTGRES_MEDIA_PASSWORD"
TEST_MEDIA_ROLE = "twobrain_rec_media"
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
DATABASE_NAME_PATTERN = re.compile(r"^twobrain_rec_test_[a-z0-9_]+$")
MAX_POSTGRES_IDENTIFIER_LENGTH = 63
SERVER_ROOT = Path(__file__).resolve().parents[2]
MEDIA_READ_ONLY_TABLES = (
    "alembic_version",
    "meetings",
    "media_revisions",
    "upload_sessions",
    "workspace_subscriptions",
    "workspaces",
)
MEDIA_WORKFLOW_COLUMNS = ("workflow_id", "workspace_id", "meeting_id", "media_revision_id", "purpose", "status", "attempt_ordinal", "created_at")
MEDIA_READ_WRITE_TABLES = (
    "playback_backfill_runs",
    "playback_normalization_attempts",
    "playback_normalization_jobs",
    "storage_reservations",
    "support_incidents",
    "track_artifacts",
)
MEDIA_INSERT_ONLY_TABLES = ("ingest_audit_events",)
MEDIA_LOCK_COLUMNS = (("meetings", "updated_at"), ("media_revisions", "updated_at"))
MEDIA_ROLE_BOOTSTRAP_LOCK_KEY = 110_202_607_18
SCHEMA_TEMPLATE_BOOTSTRAP_LOCK_KEY = 110_202_607_19


def _database_name(url: str) -> str:
    return urlparse(url).path.lstrip("/")


def _validate_disposable_database_name(database_name: str) -> None:
    if (
        not DATABASE_NAME_PATTERN.fullmatch(database_name)
        or len(database_name) > MAX_POSTGRES_IDENTIFIER_LENGTH
    ):
        pytest.fail("PostgreSQL test database name must be a bounded generated disposable name")


def _validate_loopback_postgres_url(url: str, *, expected_database: str | None = None) -> str:
    parsed = urlparse(url)
    database_name = _database_name(url)
    if (
        parsed.scheme != "postgresql+asyncpg"
        or parsed.hostname not in LOOPBACK_HOSTS
        or (expected_database is not None and database_name != expected_database)
    ):
        pytest.fail("PostgreSQL test URL must target loopback-only PostgreSQL")
    return database_name


def disposable_postgres_database_url() -> str:
    database_url = os.getenv("TWOBRAIN_DATABASE_URL")
    if not database_url:
        pytest.fail(
            "TWOBRAIN_DATABASE_URL is required; run "
            "bash apps/server/scripts/run_local_postgres_tests.sh"
        )

    parsed = urlparse(database_url)
    database_name = _database_name(database_url)
    if parsed.scheme != "postgresql+asyncpg" or parsed.hostname not in LOOPBACK_HOSTS:
        pytest.fail("TWOBRAIN_DATABASE_URL must target a disposable local PostgreSQL database")
    _validate_disposable_database_name(database_name)
    run_prefix = os.getenv(TEST_DATABASE_PREFIX_ENV)
    if run_prefix:
        _validate_disposable_database_name(run_prefix)
        if database_name != run_prefix and not database_name.startswith(f"{run_prefix}_"):
            pytest.fail("TWOBRAIN_DATABASE_URL must belong to this generated PostgreSQL test run")
    return database_url


def disposable_postgres_admin_url() -> str:
    admin_url = os.getenv(TEST_POSTGRES_ADMIN_URL_ENV)
    if not admin_url:
        pytest.fail(
            "GRAF_TEST_POSTGRES_ADMIN_URL is required; run "
            "bash apps/server/scripts/run_local_postgres_tests.sh"
        )
    _validate_loopback_postgres_url(admin_url, expected_database="postgres")
    return admin_url


def _worker_suffix(worker_id: str) -> str:
    normalized = re.sub(r"[^a-z0-9_]", "_", worker_id.lower())
    return normalized or "master"


def _database_url_for_name(base_url: str, database_name: str) -> str:
    _validate_disposable_database_name(database_name)
    return make_url(base_url).set(database=database_name).render_as_string(hide_password=False)


def _asyncpg_url(url: str) -> str:
    return url.replace("postgresql+asyncpg://", "postgresql://", 1)


def _quoted_identifier(value: str) -> str:
    return '"' + value.replace('"', '""') + '"'


def _media_database_url(
    database_url: str,
    *,
    media_database_url: str | None = None,
) -> tuple[str, str]:
    database_name = _validate_loopback_postgres_url(database_url)
    _validate_disposable_database_name(database_name)
    if media_database_url is not None:
        media_database_name = _validate_loopback_postgres_url(media_database_url)
        media_parts = make_url(media_database_url)
        if media_database_name != database_name or media_parts.username != TEST_MEDIA_ROLE:
            pytest.fail("PostgreSQL media test URL must match its disposable worker database")
        password = media_parts.password
        if not password:
            pytest.fail("PostgreSQL media test URL must include an ephemeral password")
        return media_database_url, password

    password = os.getenv(TEST_POSTGRES_MEDIA_PASSWORD_ENV) or uuid4().hex
    return (
        make_url(database_url)
        .set(username=TEST_MEDIA_ROLE, password=password)
        .render_as_string(hide_password=False),
        password,
    )


def _table_list(table_names: tuple[str, ...]) -> str:
    return ", ".join(f"public.{table_name}" for table_name in table_names)


async def ensure_disposable_media_role(
    database_url: str,
    *,
    media_database_url: str | None = None,
) -> str:
    """Create the exact media-worker role and grants inside a disposable run.

    Application tests retain their owner-backed API client, while direct worker
    calls use this narrowly granted role.  The role name is intentionally the
    production name because scheduler SQL functions verify ``session_user``.
    The surrounding test runner owns an isolated PostgreSQL container, and a
    cluster advisory lock makes concurrent xdist workers safe.
    """

    from scripts.bootstrap_runtime_database_roles import MEDIA_STORAGE_COLUMNS

    database_name = _validate_loopback_postgres_url(database_url)
    _validate_disposable_database_name(database_name)
    resolved_media_url, password = _media_database_url(
        database_url,
        media_database_url=media_database_url,
    )
    admin_connection = await asyncpg.connect(_asyncpg_url(disposable_postgres_admin_url()))
    try:
        await admin_connection.execute(
            "select pg_advisory_lock($1)", MEDIA_ROLE_BOOTSTRAP_LOCK_KEY
        )
        exists = await admin_connection.fetchval(
            "select exists(select 1 from pg_roles where rolname = $1)",
            TEST_MEDIA_ROLE,
        )
        quoted_password = await admin_connection.fetchval(
            "select quote_literal($1::text)", password
        )
        quoted_role = _quoted_identifier(TEST_MEDIA_ROLE)
        if not exists:
            await admin_connection.execute(f"create role {quoted_role}")
        await admin_connection.execute(
            f"alter role {quoted_role} with login password {quoted_password} "
            "nosuperuser nocreatedb nocreaterole noinherit noreplication nobypassrls"
        )
        await admin_connection.execute(f"alter role {quoted_role} set row_security = on")
    finally:
        try:
            await admin_connection.execute(
                "select pg_advisory_unlock($1)", MEDIA_ROLE_BOOTSTRAP_LOCK_KEY
            )
        finally:
            await admin_connection.close()

    owner_connection = await asyncpg.connect(_asyncpg_url(database_url))
    try:
        quoted_role = _quoted_identifier(TEST_MEDIA_ROLE)
        quoted_database = _quoted_identifier(database_name)
        statements = (
            f"grant connect on database {quoted_database} to {quoted_role}",
            f"grant usage on schema public to {quoted_role}",
            f"revoke all privileges on all tables in schema public from {quoted_role}",
            f"revoke all privileges on all sequences in schema public from {quoted_role}",
            f"grant select on {_table_list(MEDIA_READ_ONLY_TABLES)} to {quoted_role}",
            *(
                f"grant select ({', '.join(columns)}) on public.{table} to {quoted_role}"
                for table, columns in MEDIA_STORAGE_COLUMNS.items()
            ),
            f"grant select ({', '.join(MEDIA_WORKFLOW_COLUMNS)}) on public.processing_workflows to {quoted_role}",
            f"grant select, insert, update on {_table_list(MEDIA_READ_WRITE_TABLES)} "
            f"to {quoted_role}",
            f"grant insert on {_table_list(MEDIA_INSERT_ONLY_TABLES)} to {quoted_role}",
            *(
                f"grant update ({column_name}) on public.{table_name} to {quoted_role}"
                for table_name, column_name in MEDIA_LOCK_COLUMNS
            ),
            "revoke all privileges on function "
            "public.rec_playback_normalization_workspace_page(uuid, integer) from public",
            "revoke all privileges on function "
            "public.rec_playback_normalization_cleanup_page(integer) from public",
            "grant execute on function "
            "public.rec_playback_normalization_workspace_page(uuid, integer) "
            f"to {quoted_role}",
            "grant execute on function "
            "public.rec_playback_normalization_cleanup_page(integer) "
            f"to {quoted_role}",
        )
        for statement in statements:
            await owner_connection.execute(statement)
    finally:
        await owner_connection.close()
    return resolved_media_url


def worker_database_name(worker_id: str) -> str:
    run_prefix = _database_name(disposable_postgres_database_url())
    database_name = f"{run_prefix}_{_worker_suffix(worker_id)}"
    _validate_disposable_database_name(database_name)
    return database_name


def clean_database_name(worker_id: str) -> str:
    run_prefix = _database_name(disposable_postgres_database_url())
    database_name = f"{run_prefix}_clean_{_worker_suffix(worker_id)}_{uuid4().hex[:8]}"
    _validate_disposable_database_name(database_name)
    return database_name


def worker_postgres_database_url(worker_id: str) -> str:
    return _database_url_for_name(disposable_postgres_database_url(), worker_database_name(worker_id))


async def _create_database(database_name: str) -> None:
    _validate_disposable_database_name(database_name)
    engine = create_async_engine(
        disposable_postgres_admin_url(),
        isolation_level="AUTOCOMMIT",
        poolclass=NullPool,
    )
    try:
        async with engine.connect() as connection:
            await connection.execute(text(f'create database "{database_name}"'))
    finally:
        await engine.dispose()


async def _drop_database(database_name: str) -> None:
    _validate_disposable_database_name(database_name)
    engine = create_async_engine(
        disposable_postgres_admin_url(),
        isolation_level="AUTOCOMMIT",
        poolclass=NullPool,
    )
    try:
        async with engine.connect() as connection:
            await connection.execute(text(f'drop database if exists "{database_name}" with (force)'))
    finally:
        await engine.dispose()


def _run_alembic_upgrade_head(database_url: str) -> None:
    previous_database_url = os.environ.get("TWOBRAIN_DATABASE_URL")
    try:
        os.environ["TWOBRAIN_DATABASE_URL"] = database_url
        get_settings.cache_clear()
        config = Config(str(SERVER_ROOT / "alembic.ini"))
        config.set_main_option(
            "script_location",
            str(SERVER_ROOT / "src/twobrain_rec_server/db/migrations"),
        )
        command.upgrade(config, "head")
    finally:
        if previous_database_url is None:
            os.environ.pop("TWOBRAIN_DATABASE_URL", None)
        else:
            os.environ["TWOBRAIN_DATABASE_URL"] = previous_database_url
        get_settings.cache_clear()


def _template_database_target(database_url: str) -> tuple[str, str, str, str] | None:
    admin_url = os.getenv(TEST_POSTGRES_ADMIN_URL_ENV)
    run_prefix = os.getenv(TEST_DATABASE_PREFIX_ENV)
    if not admin_url or not run_prefix:
        return None
    if not DATABASE_NAME_PATTERN.fullmatch(run_prefix) or len(run_prefix) > MAX_POSTGRES_IDENTIFIER_LENGTH:
        return None
    try:
        target = make_url(database_url)
        admin = make_url(admin_url)
    except Exception:
        return None
    if (
        admin.drivername != "postgresql+asyncpg"
        or target.drivername != "postgresql+asyncpg"
        or admin.host not in LOOPBACK_HOSTS
        or admin.database != "postgres"
        or target.host != admin.host
        or target.port != admin.port
        or target.username != admin.username
    ):
        return None
    target_db = target.database or ""
    template_db = f"{run_prefix}_tpl"
    template_init_db = f"{run_prefix}_tpl_init"
    if (
        not target_db.startswith(f"{run_prefix}_")
        or target_db in {template_db, template_init_db}
        or not DATABASE_NAME_PATTERN.fullmatch(target_db)
        or len(target_db) > MAX_POSTGRES_IDENTIFIER_LENGTH
        or len(template_init_db) > MAX_POSTGRES_IDENTIFIER_LENGTH
    ):
        return None
    return admin_url, target_db, template_db, template_init_db


async def _wait_for_no_connections(
    admin_connection: asyncpg.Connection,
    database_name: str,
    timeout_seconds: float = 5.0,
) -> None:
    await admin_connection.execute(
        "select pg_terminate_backend(pid) "
        "from pg_stat_activity "
        "where datname = $1 and pid <> pg_backend_pid()",
        database_name,
    )
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        active = await admin_connection.fetchval(
            "select count(*) from pg_stat_activity "
            "where datname = $1 and pid <> pg_backend_pid()",
            database_name,
        )
        if active == 0:
            return
        await asyncio.sleep(0.05)


async def _prepare_schema_from_template(
    admin_url: str,
    database_url: str,
    target_db: str,
    template_db: str,
    template_init_db: str,
) -> bool:
    target_connection = await asyncpg.connect(_asyncpg_url(database_url))
    try:
        has_tables = await target_connection.fetchval(
            "select exists(select 1 from pg_tables where schemaname = 'public')"
        )
    finally:
        await target_connection.close()
    if has_tables:
        return False

    quoted_target = _quoted_identifier(target_db)
    quoted_template = _quoted_identifier(template_db)
    quoted_init = _quoted_identifier(template_init_db)

    admin_connection = await asyncpg.connect(_asyncpg_url(admin_url))
    locked = False
    try:
        await admin_connection.execute(
            "select pg_advisory_lock($1)", SCHEMA_TEMPLATE_BOOTSTRAP_LOCK_KEY
        )
        locked = True
        template_exists = await admin_connection.fetchval(
            "select exists(select 1 from pg_database where datname = $1)",
            template_db,
        )
        if not template_exists:
            await admin_connection.execute(f"drop database if exists {quoted_init} with (force)")
            await admin_connection.execute(f"create database {quoted_init}")
            init_url = _database_url_for_name(database_url, template_init_db)
            await asyncio.to_thread(_run_alembic_upgrade_head, init_url)
            await _wait_for_no_connections(admin_connection, template_init_db)
            await admin_connection.execute(
                f"alter database {quoted_init} rename to {quoted_template}"
            )
        await _wait_for_no_connections(admin_connection, template_db)
        await admin_connection.execute(f"drop database if exists {quoted_target} with (force)")
        await admin_connection.execute(
            f"create database {quoted_target} template {quoted_template}"
        )
        return True
    except Exception:
        try:
            await admin_connection.execute(f"drop database if exists {quoted_init} with (force)")
            target_exists = await admin_connection.fetchval(
                "select exists(select 1 from pg_database where datname = $1)",
                target_db,
            )
            if not target_exists:
                await admin_connection.execute(f"create database {quoted_target}")
        except Exception:
            pass
        return False
    finally:
        try:
            if locked:
                await admin_connection.execute(
                    "select pg_advisory_unlock($1)", SCHEMA_TEMPLATE_BOOTSTRAP_LOCK_KEY
                )
        finally:
            await admin_connection.close()


def prepare_schema(database_url: str) -> None:
    """Bring a disposable worker database to the real application schema head.

    ``Base.metadata.create_all`` is intentionally insufficient here: the
    production schema also contains migration-managed PostgreSQL functions,
    policies, and grants.  Within a shared disposable test container, Alembic
    upgrades a single template database once under a cluster advisory lock and
    each empty xdist worker database is cloned via ``CREATE DATABASE ... TEMPLATE``
    with a fail-safe fallback to direct ``alembic upgrade head``.
    """

    template_target = _template_database_target(database_url)
    if template_target is not None:
        admin_url, target_db, template_db, template_init_db = template_target
        try:
            cloned = asyncio.run(
                _prepare_schema_from_template(
                    admin_url, database_url, target_db, template_db, template_init_db
                )
            )
        except Exception:
            cloned = False
        if cloned:
            get_settings.cache_clear()
            return
    _run_alembic_upgrade_head(database_url)


def _quoted_metadata_tables() -> str:
    tables = sorted(
        Base.metadata.tables.values(),
        key=lambda table: (table.schema or "public", table.name),
    )
    if not tables:
        raise RuntimeError("PostgreSQL test baseline has no mapped tables")
    return ", ".join(
        f'"{table.schema or "public"}"."{table.name}"' for table in tables
    )


async def reset_mapped_tables(database_url: str) -> None:
    engine = create_async_engine(database_url, poolclass=NullPool)
    try:
        async with engine.begin() as connection:
            await connection.execute(
                text(f"truncate table {_quoted_metadata_tables()} restart identity cascade")
            )
    finally:
        await engine.dispose()


@pytest.fixture(scope="session")
def postgres_test_worker_id(pytestconfig: pytest.Config) -> str:
    worker_input = getattr(pytestconfig, "workerinput", {})
    return str(worker_input.get("workerid", "master"))


@pytest.fixture(scope="session")
def postgres_worker_database_url(postgres_test_worker_id: str) -> Iterator[str]:
    database_name = worker_database_name(postgres_test_worker_id)
    database_url = worker_postgres_database_url(postgres_test_worker_id)
    asyncio.run(_create_database(database_name))
    try:
        yield database_url
    finally:
        asyncio.run(_drop_database(database_name))

@pytest.fixture
def postgres_clean_database_url(postgres_test_worker_id: str) -> Iterator[str]:
    database_name = clean_database_name(postgres_test_worker_id)
    database_url = _database_url_for_name(disposable_postgres_database_url(), database_name)
    asyncio.run(_create_database(database_name))
    try:
        yield database_url
    finally:
        asyncio.run(_drop_database(database_name))


ISOLATED_CLUSTER_CALL_TIMEOUT_SECONDS = 15
ISOLATED_CLUSTER_READY_DEADLINE_SECONDS = 60
ISOLATED_CLUSTER_CLEANUP_TIMEOUT_SECONDS = 30
ISOLATED_CLUSTER_CONTAINER_PREFIX = "graf-postgres-test-bootstrap-"


def isolated_cluster_container_name(database_url: str) -> str:
    """Name the container that owns an isolated-cluster URL.

    The container and the database share one uuid suffix, so a test can address
    its own cluster directly.  Scanning every ``graf-postgres-test-bootstrap-*``
    container is unsafe once such tests run beside other workers: a sibling's
    container can disappear between ``docker ps`` and ``docker port``.
    """
    database = make_url(database_url).database or ""
    suffix = database.removeprefix(TEST_DATABASE_PREFIX)
    if not database.startswith(TEST_DATABASE_PREFIX) or not re.fullmatch(r"[0-9a-f]{32}", suffix):
        pytest.fail("URL does not name an isolated bootstrap PostgreSQL database", pytrace=False)
    return f"{ISOLATED_CLUSTER_CONTAINER_PREFIX}{suffix}"


@dataclass(frozen=True)
class WorkerIsolatedCluster:
    owner_url: str
    template_database: str
    admin_url: str
    metadata: dict[str, str]


async def _clone_from_template(
    admin_url: str,
    template_db: str,
    target_db: str,
    connect_roles: tuple[str, ...] = (),
) -> None:
    _validate_loopback_postgres_url(admin_url, expected_database="postgres")
    _validate_disposable_database_name(template_db)
    _validate_disposable_database_name(target_db)
    admin_connection = await asyncpg.connect(_asyncpg_url(admin_url))
    try:
        await _wait_for_no_connections(admin_connection, template_db)
        quoted_target = _quoted_identifier(target_db)
        quoted_template = _quoted_identifier(template_db)
        await admin_connection.execute(
            f"create database {quoted_target} template {quoted_template}"
        )
        if connect_roles:
            quoted_roles = ", ".join(_quoted_identifier(role) for role in connect_roles)
            await admin_connection.execute(
                f"grant connect on database {quoted_target} to {quoted_roles}"
            )
    finally:
        await admin_connection.close()


async def _drop_database_by_admin_url(admin_url: str, database_name: str) -> None:
    _validate_loopback_postgres_url(admin_url, expected_database="postgres")
    _validate_disposable_database_name(database_name)
    admin_connection = await asyncpg.connect(_asyncpg_url(admin_url))
    try:
        await admin_connection.execute(
            f"drop database if exists {_quoted_identifier(database_name)} with (force)"
        )
    finally:
        await admin_connection.close()


def bootstrap_isolated_cluster_roles(database_url: str) -> dict[str, str]:
    """Run runtime role bootstrap once on a worker-owned template database."""
    from scripts import bootstrap_runtime_database_roles as bootstrap

    parsed = make_url(database_url)
    passwords = {
        "TWOBRAIN_DB_OWNER_PASSWORD_FILE": parsed.password or "",
        "TWOBRAIN_DB_APP_PASSWORD_FILE": uuid4().hex,
        "TWOBRAIN_DB_MAINTENANCE_PASSWORD_FILE": uuid4().hex,
        "TWOBRAIN_DB_MEDIA_PASSWORD_FILE": uuid4().hex,
    }
    with pytest.MonkeyPatch.context() as environment:
        environment.setattr(bootstrap, "_read_secret", passwords.__getitem__)
        for key, value in {"HOST": parsed.host, "PORT": str(parsed.port), "NAME": parsed.database}.items():
            environment.setenv(f"TWOBRAIN_DB_{key}", value)
        asyncio.run(bootstrap._bootstrap())
    return passwords


class WorkerClusterRegistry:
    """Own at most one disposable PostgreSQL container per role profile per worker.

    Every test receives a fresh database cloned via ``CREATE DATABASE ... TEMPLATE``
    and dropped on teardown. Tests that mutate cluster-level roles, TLS, migrations
    needing container exec, or bootstrap failure paths must keep using
    ``postgres_isolated_cluster_database_url``.
    """

    def __init__(self) -> None:
        self._stack = ExitStack()
        self._clusters: dict[str, WorkerIsolatedCluster] = {}

    def get_or_create(
        self,
        profile: str,
        initializer: Callable[[str], dict[str, str]] | None = None,
    ) -> WorkerIsolatedCluster:
        cluster = self._clusters.get(profile)
        if cluster is not None:
            return cluster
        url = self._stack.enter_context(isolated_postgres_cluster())
        parsed = make_url(url)
        admin_url = parsed.set(database="postgres").render_as_string(hide_password=False)
        template_database = parsed.database or ""
        metadata = initializer(url) if initializer is not None else {}
        cluster = WorkerIsolatedCluster(
            owner_url=url,
            template_database=template_database,
            admin_url=admin_url,
            metadata=metadata,
        )
        self._clusters[profile] = cluster
        return cluster

    @contextmanager
    def fresh_database(
        self,
        profile: str,
        initializer: Callable[[str], dict[str, str]] | None = None,
        *,
        connect_roles: tuple[str, ...] = (),
    ) -> Iterator[tuple[str, dict[str, str]]]:
        cluster = self.get_or_create(profile, initializer)
        # Distinct `_c_` prefix prevents isolated_cluster_container_name() from
        # treating a shared worker cluster as a single-test container.
        database_name = f"{TEST_DATABASE_PREFIX}c_{uuid4().hex}"
        _validate_disposable_database_name(database_name)
        asyncio.run(
            _clone_from_template(
                cluster.admin_url,
                cluster.template_database,
                database_name,
                connect_roles,
            )
        )
        try:
            url = make_url(cluster.admin_url).set(database=database_name).render_as_string(hide_password=False)
            yield url, cluster.metadata
        finally:
            asyncio.run(_drop_database_by_admin_url(cluster.admin_url, database_name))

    def close(self) -> None:
        self._stack.close()


@pytest.fixture
def postgres_isolated_cluster_database_url() -> Iterator[str]:
    """Own a cluster for proofs that create the fixed production role names."""
    with isolated_postgres_cluster() as url:
        yield url


@pytest.fixture(scope="session")
def postgres_worker_cluster_registry() -> Iterator[WorkerClusterRegistry]:
    """Share migrated per-profile PostgreSQL containers within one pytest worker."""
    registry = WorkerClusterRegistry()
    try:
        yield registry
    finally:
        registry.close()


@contextmanager
def isolated_postgres_cluster(*, tls_directory: Path | None = None) -> Iterator[str]:
    suffix = uuid4().hex
    container = f"{ISOLATED_CLUSTER_CONTAINER_PREFIX}{suffix}"
    database = f"{TEST_DATABASE_PREFIX}{suffix}"
    password = uuid4().hex
    cleanup_needed = False
    stage = "start"

    deadline = time.monotonic() + ISOLATED_CLUSTER_READY_DEADLINE_SECONDS

    def call_budget() -> float:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            pytest.fail(f"isolated bootstrap PostgreSQL did not become ready (stage={stage})", pytrace=False)
        return min(ISOLATED_CLUSTER_CALL_TIMEOUT_SECONDS, remaining)

    def docker(*args: str, timeout: float) -> subprocess.CompletedProcess[str]:
        try:
            return subprocess.run(
                ["docker", *args], capture_output=True, text=True, check=False,
                timeout=timeout, env={**os.environ, "POSTGRES_PASSWORD": password},
            )
        except (OSError, subprocess.TimeoutExpired):
            pass
        # A loaded runner can exceed a short per-command timeout, so every call
        # is bounded by the readiness budget instead of a fixed five seconds,
        # while a real hang still fails closed with the stage that hung.
        pytest.fail(
            f"isolated bootstrap PostgreSQL command failed or timed out (stage={stage})",
            pytrace=False,
        )

    def remove_container() -> None:
        nonlocal cleanup_needed, stage
        stage = "cleanup"
        removed = docker("rm", "--force", "--volumes", container, timeout=ISOLATED_CLUSTER_CLEANUP_TIMEOUT_SECONDS)
        if removed.returncode:
            remaining = docker(
                "container", "ls", "--all", "--filter", f"name=^/{container}$", "--format", "{{.Names}}",
                timeout=ISOLATED_CLUSTER_CLEANUP_TIMEOUT_SECONDS,
            )
            if remaining.returncode or remaining.stdout.strip():
                pytest.fail("cannot confirm isolated bootstrap PostgreSQL cleanup", pytrace=False)
        cleanup_needed = False
        print("postgres_bootstrap stage=cleanup status=confirmed")

    startup = ["postgres:17-alpine"]
    if tls_directory is not None:
        startup = [
            "--pull=never", "--tmpfs", "/run/graf-tls:rw",
            "--mount", f"type=bind,source={tls_directory},target=/graf-test-certs,readonly",
            "--entrypoint", "sh", "postgres:17-alpine", "-eu", "-c",
            "cp /graf-test-certs/server.crt /graf-test-certs/server.key /run/graf-tls/; "
            "chown postgres:postgres /run/graf-tls/server.crt /run/graf-tls/server.key; "
            "chmod 0600 /run/graf-tls/server.key; "
            "exec /usr/local/bin/docker-entrypoint.sh postgres -c ssl=on "
            "-c ssl_cert_file=/run/graf-tls/server.crt -c ssl_key_file=/run/graf-tls/server.key",
        ]

    try:
        for attempt in (1, 2):
            stage = "start"
            start_timeout = call_budget()
            cleanup_needed = True
            start_error = False
            try:
                result = subprocess.run(
                    ["docker", "run", "--detach", "--rm", "--name", container,
                     "--env", "POSTGRES_DB=postgres", "--env", "POSTGRES_USER=twobrain_rec",
                     # docker cp needs a volume for snapshot artifacts. This fixture removes it with the container.
                     "--env", "POSTGRES_PASSWORD", "--mount", "type=volume,target=/var/lib/postgresql/data",
                     "--publish", "127.0.0.1::5432", *startup],
                    capture_output=True, text=True, check=False,
                    timeout=start_timeout,
                    env={**os.environ, "POSTGRES_PASSWORD": password},
                )
            except subprocess.TimeoutExpired:
                result = None
            except OSError:
                start_error = True
            if start_error:
                pytest.fail("cannot start isolated bootstrap PostgreSQL", pytrace=False)
            if result is None:
                print(f"postgres_bootstrap stage=start attempt={attempt} status=timeout")
                remove_container()
                if attempt == 2:
                    pytest.fail("isolated bootstrap PostgreSQL start timed out twice", pytrace=False)
                continue
            if result.returncode:
                pytest.fail("cannot start isolated bootstrap PostgreSQL", pytrace=False)
            break
        while True:
            stage = "ready"
            logs = docker("logs", container, timeout=call_budget())
            if "PostgreSQL init process complete; ready for start up." in logs.stdout + logs.stderr:
                ready = docker(
                    "exec", container, "pg_isready", "--username=twobrain_rec", "--dbname=postgres",
                    timeout=call_budget(),
                )
                if not ready.returncode:
                    stage = "create"
                    created = docker(
                        "exec", container, "psql", "--set=ON_ERROR_STOP=1",
                        "--username=twobrain_rec", "--dbname=postgres",
                        "--command", f'create database "{database}"',
                        timeout=call_budget(),
                    )
                    if not created.returncode:
                        break
            time.sleep(min(0.25, call_budget()))
        stage = "port"
        port_result = docker("port", container, "5432/tcp", timeout=call_budget())
        match = re.fullmatch(r"127\.0\.0\.1:([0-9]+)\s*", port_result.stdout)
        if port_result.returncode or not match or not 0 < int(match[1]) < 65536:
            pytest.fail("isolated bootstrap PostgreSQL must expose a loopback port", pytrace=False)
        url = f"postgresql+asyncpg://twobrain_rec:{password}@127.0.0.1:{match[1]}/{database}"
        with pytest.MonkeyPatch.context() as environment:
            if tls_directory is not None:
                environment.setenv("PGSSLMODE", "verify-full")
                environment.setenv("PGSSLROOTCERT", str(tls_directory / "ca.crt"))
            prepare_schema(url)
        yield url
    finally:
        if cleanup_needed:
            remove_container()
