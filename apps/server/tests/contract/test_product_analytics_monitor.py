"""T123 on the migrated application schema and the actual psql entry point."""

import asyncio
import configparser
import json
import os
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from tests.conftest import _seed_database
from tests.fakes.auth_contexts import DEVICE_ID, ORG_ID, USER_ID, WORKSPACE_ID
from twobrain_rec_server.db.models import (
    ClientAcquisitionAttribute,
    Meeting,
    ProductActivationMilestone,
    UserIdentity,
)

SCRIPT = Path(__file__).resolve().parents[4] / "infra/scripts/product-analytics-monitor.py"


def created(day, month=1, year=2026):
    return datetime(year, month, day, tzinfo=UTC)


def test_report_reads_complete_scope_and_refuses_partial_or_wrong_database(
    postgres_isolated_cluster_database_url, tmp_path,
):
    from sqlalchemy.ext.asyncio import async_sessionmaker

    target = make_url(postgres_isolated_cluster_database_url)
    password = uuid4().hex
    smoke_owner, smoke_alias, old_owner, old_alias, recent = (uuid4() for _ in range(5))

    async def seed():
        await _seed_database(postgres_isolated_cluster_database_url)
        engine = create_async_engine(postgres_isolated_cluster_database_url, poolclass=NullPool)
        try:
            async with engine.begin() as conn:
                for role in ("twobrain_rec_maintenance", "operator_scope_test"):
                    await conn.execute(text(f"CREATE ROLE {role} LOGIN NOSUPERUSER NOBYPASSRLS PASSWORD '{password}'"))
                await conn.execute(text("""
                    GRANT SELECT ON public.user_identities, public.meetings,
                    public.client_acquisition_attributes, public.product_activation_milestones
                    TO operator_scope_test
                """))
                # Mirror the existing maintenance fixture ACL in this disposable cluster.
                await conn.execute(text("GRANT SELECT ON ALL TABLES IN SCHEMA public TO twobrain_rec_maintenance"))
                await conn.execute(text("UPDATE public.user_identities SET created_at = :stamp WHERE id = :account"),
                                   {"stamp": created(5), "account": USER_ID})
            async with async_sessionmaker(engine)() as session:
                for account, name, stamp in (
                    (smoke_owner, "Synthetic smoke root", created(8)),
                    (old_owner, "Synthetic old root", created(8)),
                    (recent, "Synthetic later account", created(24)),
                ):
                    session.add(UserIdentity(id=account, organization_id=ORG_ID, external_subject=str(account),
                                             display_name=name, created_at=stamp))
                await session.flush()
                for account, parent, name, stamp in (
                    (smoke_alias, smoke_owner, "Internal Smoke User", created(5)),
                    (old_alias, old_owner, "Synthetic old alias", created(31, 12, 2025)),
                ):
                    session.add(UserIdentity(id=account, organization_id=ORG_ID, external_subject=str(account),
                                             display_name=name, created_at=stamp, status="merged",
                                             merged_into_user_id=parent))
                for day, deletion in ((5, "none"), (6, "none"), (7, "requested"), (26, "none")):
                    session.add(Meeting(workspace_id=WORKSPACE_ID, created_by_user_id=USER_ID, device_id=DEVICE_ID,
                                        local_recording_id=str(day), title="SYNTHETIC PRIVATE TITLE",
                                        created_at=created(day), duration_seconds=15, processing_status="processed",
                                        deletion_state=deletion))
                session.add(ClientAcquisitionAttribute(account_id=USER_ID, landing_path="/download",
                                                       attribution_confidence="unknown", captured_at=created(5)))
                session.add(ProductActivationMilestone(
                    account_id=USER_ID, event_name="desktop_account_connected", event_id=uuid4(),
                    occurred_at=created(6), accepted_at=created(6), source_kind="server", safe_payload={},
                    posthog_state="submitted", yandex_state="not_requested",
                ))
                await session.commit()
        finally:
            await engine.dispose()

    asyncio.run(seed())
    config = configparser.ConfigParser(interpolation=None)
    for profile, role in (("monitor", "twobrain_rec_maintenance"), ("restricted", "operator_scope_test")):
        config[profile] = {
            "host": target.host, "port": str(target.port), "dbname": target.database,
            "user": role, "password": password,
        }
    profile_file = tmp_path / "pg_service.conf"
    with os.fdopen(os.open(profile_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as handle:
        config.write(handle, space_around_delimiters=False)
    output = tmp_path / "private"
    env = {**os.environ, "PGSERVICEFILE": str(profile_file)}

    def report(profile="monitor", database=target.database, since="2026-01-05", until="2026-01-26"):
        return subprocess.run([
            "python3", str(SCRIPT), "--since", since, "--until", until, "--service", profile,
            "--expected-database", database, "--operator-id", "synthetic",
            "--output-dir", str(output),
        ], capture_output=True, text=True, timeout=40, env=env)

    accepted = report()
    assert accepted.returncode == 0, accepted.stdout
    raw = (output / "report.json").read_text()
    assert "SYNTHETIC PRIVATE TITLE" not in raw and str(USER_ID) not in raw
    scopes = json.loads(raw)["scopes"]
    assert scopes["all_active"]["active_accounts"] == 4
    assert scopes["all_active"]["new_accounts"] == 3
    accounts = scopes["without_known_smoke"]
    assert accounts["active_accounts"] == 3 and accounts["new_accounts"] == 2
    assert accounts["accounts_with_processed"] == 1 and accounts["meetings"] == 2
    assert accounts["processing"] == {"processed": 2}
    assert accounts["attribution"] == {"missing": 1, "unknown": 1}
    assert accounts["milestones"] == {"desktop_account_connected": 1}
    assert accounts["posthog"] == {"submitted": 1} and accounts["yandex"] == {"not_requested": 1}
    cohorts = {(row["week"], row["end_day"]): (row["eligible"], row["returned"]) for row in accounts["cohorts"]}
    assert cohorts[("2026-01-05", 7)] == (1, 1)
    assert cohorts[("2026-01-05", 28)] == (0, 0)
    assert cohorts[("2026-01-19", 7)] == (0, 0)

    assert report(until="2026-01-12").returncode == 0
    week = json.loads((output / "report.json").read_text())
    assert week["since"] == "2026-01-05" and week["until"] == "2026-01-12"
    assert week["scopes"]["without_known_smoke"]["new_accounts"] == 1

    for denied in (report(profile="restricted"), report(database="wrong_database"), report(until="2099-01-26")):
        assert denied.returncode == 2 and not denied.stderr
    readback = json.loads((output / "report.json").read_text())
    assert readback["status"] == "unavailable" and "scopes" not in readback

    async def restrict_selection():
        engine = create_async_engine(postgres_isolated_cluster_database_url, poolclass=NullPool)
        try:
            async with engine.begin() as conn:
                await conn.execute(text("CREATE POLICY restrict_probe ON public.meetings AS RESTRICTIVE FOR SELECT USING (false)"))
        finally:
            await engine.dispose()

    asyncio.run(restrict_selection())
    assert report().returncode == 2
