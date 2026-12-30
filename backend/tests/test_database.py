import asyncio
import threading
import time

import httpx
from sqlalchemy.pool import NullPool, QueuePool

from backend import connection, main
from backend import database as tables

URL = "postgresql://postgres.ref:secret@pooler.example.com:5432/postgres"


def test_without_database_url_the_backend_uses_sqlite():
    engine = tables.engine()
    assert engine.dialect.name == "sqlite"
    assert isinstance(engine.pool, NullPool)


def test_database_url_picks_postgres_with_a_small_pool(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", URL)
    assert tables.database_url().startswith("postgresql+psycopg://")
    engine = tables.engine()
    assert engine.dialect.name == "postgresql"
    assert isinstance(engine.pool, QueuePool)
    assert engine.pool.size() == tables.MAX_CONNECTIONS == 4
    assert engine.pool._max_overflow == 0  # noqa: SLF001


def test_the_tables_need_no_schema_in_their_names():
    assert all(table.schema is None for table in tables.metadata.tables.values())


class CountingEngine:
    """Wraps the engine to count the connections open at once."""

    def __init__(self, real):
        self.real = real
        self.lock = threading.Lock()
        self.open = 0
        self.most = 0

    def connect(self):
        connection = self.real.connect()
        with self.lock:
            self.open += 1
            self.most = max(self.most, self.open)
        close = connection.close

        def counted_close():
            with self.lock:
                self.open -= 1
            close()

        connection.close = counted_close
        time.sleep(0.02)
        return connection


def test_many_requests_at_once_wait_for_a_connection_without_a_thread(monkeypatch):
    counting = CountingEngine(tables.engine())
    monkeypatch.setattr(connection, "engine", lambda: counting)

    async def many():
        transport = httpx.ASGITransport(app=main.app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://test"
        ) as http:
            return await asyncio.gather(*(http.get("/api/claims") for _ in range(60)))

    responses = asyncio.run(many())
    assert [r.status_code for r in responses] == [200] * 60
    assert counting.most == tables.MAX_CONNECTIONS
    assert counting.open == 0
