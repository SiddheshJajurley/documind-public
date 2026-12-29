"""Live list (GET /v1/extractions/stream): Server-Sent Events fed by PostgreSQL LISTEN.

Migration 0006 makes every insert, update and delete of an extraction send a NOTIFY on
`extraction_changes` with {"id", "status", "op"}. Each open stream holds one database connection
that LISTENs and passes each notification on as an SSE `change` event; the page then reloads
the list once. Between events a comment line goes out every HEARTBEAT seconds, which keeps
proxies from closing the idle stream and lets the server notice a closed tab.

The connection is a plain (sync) psycopg one, waited on in a worker thread: psycopg's async
mode needs a selector event loop, which Windows (where the tests run) does not use by default.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable

import psycopg
from sqlalchemy.engine import make_url
from starlette.concurrency import run_in_threadpool

CHANNEL = "extraction_changes"
HEARTBEAT = 10.0  # seconds
RETRY_MS = 3000  # how soon a browser reconnects after the stream drops


def _libpq_url(database_url: str) -> str:
    """SQLAlchemy's 'postgresql+psycopg://' URL as psycopg itself takes it."""
    return make_url(database_url).set(drivername="postgresql").render_as_string(hide_password=False)


async def extraction_changes(
    database_url: str,
    is_disconnected: Callable[[], Awaitable[bool]],
    heartbeat: float = HEARTBEAT,
) -> AsyncIterator[str]:
    conn = await run_in_threadpool(psycopg.connect, _libpq_url(database_url), autocommit=True)
    try:
        await run_in_threadpool(conn.execute, f"LISTEN {CHANNEL}")
        # Sent at once: the browser sees the stream open (and learns the retry delay).
        yield f"retry: {RETRY_MS}\n: listening\n\n"

        def wait() -> list[str]:
            return [n.payload for n in conn.notifies(timeout=heartbeat, stop_after=1)]

        while not await is_disconnected():
            payloads = await run_in_threadpool(wait)
            if not payloads:
                yield ": ping\n\n"
            for payload in payloads:
                yield f"event: change\ndata: {payload}\n\n"
    finally:
        await run_in_threadpool(conn.close)
