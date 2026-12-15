"""The operator's database session must go away even when asyncpg cannot cancel (F273 T113)."""

import asyncio
import time
from contextlib import suppress

import asyncpg
import pytest
from sqlalchemy.engine import make_url

from twobrain_rec_server.product_analytics import activation_operator as operator

pytestmark = pytest.mark.postgres


def test_failed_cancel_request_does_not_leave_the_session_open(
    postgres_isolated_cluster_database_url, monkeypatch
):
    """Postgres may reset the connection that carries a cancel request.

    asyncpg then fails ``close()`` after it has marked its protocol "closing", which turns its
    own ``abort()`` into a no-op, and the socket stays open: the server keeps the session until
    the client object is garbage collected. This reproduces that failure without any timing.
    """
    url = make_url(postgres_isolated_cluster_database_url)
    connect = {
        "host": url.host,
        "port": url.port,
        "user": url.username,
        "password": url.password,
        "database": "postgres",
    }

    async def cancel_request_reset(self, waiter):
        waiter.set_exception(ConnectionResetError("synthetic cancel reset"))

    monkeypatch.setattr(asyncpg.Connection, "_cancel", cancel_request_reset)

    async def run():
        admin = await asyncpg.connect(**connect)
        try:
            with pytest.raises(ConnectionResetError):
                async with operator._physical_connection(
                    deadline=time.monotonic() + 30, **connect
                ) as connection:
                    query = asyncio.create_task(connection.execute("SELECT pg_sleep(0.5)"))
                    await asyncio.sleep(0.1)
                    query.cancel()
                    with suppress(asyncio.CancelledError):
                        await query
            # The client object is still referenced here, so only an explicit close of the
            # socket can make the session disappear.
            settle_until = time.monotonic() + 5
            while True:
                leftover = await admin.fetch(
                    "SELECT state FROM pg_stat_activity "
                    "WHERE application_name='graf-activation-preflight'"
                )
                if not leftover or time.monotonic() >= settle_until:
                    break
                await asyncio.sleep(0.05)
            assert not leftover, [dict(row) for row in leftover]
            assert connection is not None
        finally:
            await admin.close()

    asyncio.run(run())
