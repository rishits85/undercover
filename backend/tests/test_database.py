from sqlalchemy.pool import NullPool, QueuePool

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
