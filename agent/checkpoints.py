"""Where the claim graph saves its progress after every step.

With DATABASE_URL set, progress goes in Postgres (Supabase) through LangGraph's
synchronous PostgresSaver, in the undercover schema beside the backend's tables.
The saver is synchronous because async Postgres connections don't work with
Windows' default event loop. Without DATABASE_URL, as in the tests, progress is
kept in memory for the life of the process.
"""

import os
from collections.abc import Iterator
from contextlib import contextmanager

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.postgres import PostgresSaver
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

SCHEMA = "undercover"
MAX_CONNECTIONS = 4


class Savers:
    """The saver this process keeps its progress in, opened by open_saver."""

    current: BaseCheckpointSaver = InMemorySaver()


def saver() -> BaseCheckpointSaver:
    return Savers.current


@contextmanager
def open_saver() -> Iterator[BaseCheckpointSaver]:
    """Open the process's saver: Postgres with DATABASE_URL, in memory without."""
    url = os.getenv("DATABASE_URL")
    if not url:
        yield saver()
        return
    settings = {
        "autocommit": True,
        "prepare_threshold": 0,
        "row_factory": dict_row,
        "options": f"-c search_path={SCHEMA}",
    }
    with ConnectionPool(
        url, min_size=1, max_size=MAX_CONNECTIONS, kwargs=settings
    ) as pool:
        with pool.connection() as connection:
            connection.execute(f"CREATE SCHEMA IF NOT EXISTS {SCHEMA}")
        postgres = PostgresSaver(pool)  # pyright: ignore[reportArgumentType]
        postgres.setup()
        previous, Savers.current = Savers.current, postgres
        try:
            yield postgres
        finally:
            Savers.current = previous
