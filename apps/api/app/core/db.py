"""Database access. One asyncpg pool per process; every write runs in a
transaction together with its audit event."""

import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from urllib.parse import quote, unquote

import asyncpg

_pool: asyncpg.Pool | None = None


async def _init_conn(conn: asyncpg.Connection) -> None:
    for t in ("json", "jsonb"):
        await conn.set_type_codec(t, encoder=json.dumps, decoder=json.loads, schema="pg_catalog")


def normalize_dsn(raw: str) -> str:
    """URL-encode the password. Supabase's generated passwords can contain
    characters such as @, # or / that break URI parsing; brackets left from the
    [YOUR-PASSWORD] placeholder are removed."""
    raw = raw.strip().strip('"').strip("'")
    scheme, sep, rest = raw.partition("://")
    userinfo, at, hostpart = rest.rpartition("@")
    if not sep or not at:
        return raw
    user, colon, password = userinfo.partition(":")
    if password.startswith("[") and password.endswith("]"):
        password = password[1:-1]
    return f"{scheme}://{user}{colon}{quote(unquote(password), safe='')}@{hostpart}"


async def open_pool(dsn: str) -> asyncpg.Pool:
    global _pool
    # statement_cache_size=0 because Supabase's transaction pooler does not keep
    # prepared statements between transactions.
    # min_size=0: start-up never waits on the database, so a connection problem
    # shows in /health instead of stopping the service.
    _pool = await asyncpg.create_pool(
        normalize_dsn(dsn), min_size=0, max_size=5, statement_cache_size=0, init=_init_conn
    )
    return _pool


async def close_pool() -> None:
    global _pool
    if _pool is not None:
        await _pool.close()
        _pool = None


def pool() -> asyncpg.Pool:
    if _pool is None:
        raise RuntimeError("Database pool is not open")
    return _pool


@asynccontextmanager
async def transaction() -> AsyncIterator[asyncpg.Connection]:
    async with pool().acquire() as conn, conn.transaction():
        yield conn


@asynccontextmanager
async def connection() -> AsyncIterator[asyncpg.Connection]:
    async with pool().acquire() as conn:
        yield conn


async def ping() -> str:
    if _pool is None:
        return "not configured"
    try:
        async with _pool.acquire(timeout=5) as conn:
            await conn.fetchval("select 1")
        return "ok"
    except Exception as e:  # noqa: BLE001
        return f"error: {type(e).__name__}"
