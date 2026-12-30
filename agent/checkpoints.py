"""Where the claim graph saves its progress after every step.

With DATABASE_URL set, progress goes in Postgres (Supabase) through LangGraph's
synchronous PostgresSaver, in the undercover schema beside the backend's tables.
The saver is synchronous because async Postgres connections don't work with
Windows' default event loop. PostgresSaver holds a lock around every read and
write, so each claim run gets a saver of its own on the process's shared pool of
at most 4 connections; a claim agent waits for a free connection rather than fail.
Without DATABASE_URL, as in the tests, progress is kept in memory for the life of
the process.
"""

import os
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.postgres import PostgresSaver
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

SCHEMA = "undercover"
MAX_CONNECTIONS = 4
WAIT_FOR_CONNECTION = 300


class Savers:
    """The process's pool for Postgres, opened by open_saver, or memory without it."""

    pool: ConnectionPool[Any] | None = None
    memory: BaseCheckpointSaver = InMemorySaver()


def saver() -> BaseCheckpointSaver:
    """Return a saver for one claim run, on the process's shared pool."""
    if Savers.pool is None:
        return Savers.memory
    return PostgresSaver(Savers.pool)  # pyright: ignore[reportArgumentType]


@contextmanager
def open_saver() -> Iterator[None]:
    """Open the process's pool for Postgres with DATABASE_URL, or use memory."""
    url = os.getenv("DATABASE_URL")
    if not url:
        yield
        return
    settings = {
        "autocommit": True,
        "prepare_threshold": 0,
        "row_factory": dict_row,
        "options": f"-c search_path={SCHEMA}",
    }
    with ConnectionPool(
        url,
        min_size=1,
        max_size=MAX_CONNECTIONS,
        timeout=WAIT_FOR_CONNECTION,
        kwargs=settings,
    ) as pool:
        with pool.connection() as connection:
            connection.execute(f"CREATE SCHEMA IF NOT EXISTS {SCHEMA}")
        PostgresSaver(pool).setup()  # pyright: ignore[reportArgumentType]
        Savers.pool = pool
        try:
            yield
        finally:
            Savers.pool = None
