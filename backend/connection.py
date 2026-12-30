"""The database connection for one request, and the helpers every route shares."""

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Annotated
from weakref import WeakKeyDictionary

from fastapi import Depends
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import Connection

from backend.database import MAX_CONNECTIONS, engine

GATES: WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Semaphore] = (
    WeakKeyDictionary()
)


def connection_gate() -> asyncio.Semaphore:
    """Return the server's gate to its connections, one per event loop.

    A request waits at the gate without holding one of the server's threads, so
    the requests that hold the connections always have a thread to finish on.
    Waiting inside the pool instead held a thread each, and with more claim
    agents than threads every thread waited and nothing finished.
    """
    loop = asyncio.get_running_loop()
    if loop not in GATES:
        GATES[loop] = asyncio.Semaphore(MAX_CONNECTIONS)
    return GATES[loop]


async def database() -> AsyncIterator[Connection]:
    """Open the database for one request and commit if the request succeeds."""
    async with connection_gate():
        connection = await run_in_threadpool(engine().connect)
        try:
            yield connection
            await run_in_threadpool(connection.commit)
        finally:
            await run_in_threadpool(connection.close)


Database = Annotated[Connection, Depends(database)]


def now() -> str:
    """Return the current time in UTC, to the second."""
    return datetime.now(UTC).isoformat(timespec="seconds")


def precise_now() -> str:
    """Return the current time in UTC, to the millisecond, for timing work."""
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def seconds_between(started_at: str, finished_at: str | None) -> float | None:
    """Return the seconds from one time to another, or None if not finished."""
    if finished_at is None:
        return None
    started = datetime.fromisoformat(started_at)
    return round((datetime.fromisoformat(finished_at) - started).total_seconds(), 3)


def dollars(amount: float) -> str:
    """Format an amount like $1,250.00."""
    return f"${amount:,.2f}"
