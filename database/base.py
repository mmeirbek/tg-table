import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy import text
from sqlalchemy.exc import DisconnectionError, InterfaceError, OperationalError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

log = logging.getLogger(__name__)

# Errors that mean "the database is unreachable", as opposed to a bad query.
DB_UNAVAILABLE = (OperationalError, InterfaceError, DisconnectionError, OSError, TimeoutError)


class Base(DeclarativeBase):
    pass


_engine: AsyncEngine | None = None
_sessionmaker: async_sessionmaker[AsyncSession] | None = None


def init_engine(url: str) -> AsyncEngine:
    global _engine, _sessionmaker
    _engine = create_async_engine(url, pool_pre_ping=True, pool_size=10, max_overflow=10)
    _sessionmaker = async_sessionmaker(_engine, expire_on_commit=False)
    return _engine


async def dispose_engine() -> None:
    global _engine, _sessionmaker
    if _engine is not None:
        await _engine.dispose()
    _engine = None
    _sessionmaker = None


def sessionmaker() -> async_sessionmaker[AsyncSession]:
    if _sessionmaker is None:
        raise RuntimeError("Database engine is not initialised")
    return _sessionmaker


@asynccontextmanager
async def tx() -> AsyncIterator[AsyncSession]:
    """A session whose work is committed on success and rolled back on any error."""
    async with sessionmaker()() as session:
        async with session.begin():
            yield session


async def wait_for_db(url: str, attempts: int = 30, delay: float = 2.0) -> None:
    engine = create_async_engine(url, pool_pre_ping=True)
    try:
        for attempt in range(1, attempts + 1):
            try:
                async with engine.connect() as conn:
                    await conn.execute(text("SELECT 1"))
                log.info("Database is reachable")
                return
            except DB_UNAVAILABLE as exc:
                log.warning("Database not reachable (attempt %d/%d): %s", attempt, attempts, type(exc).__name__)
                if attempt == attempts:
                    raise
                await asyncio.sleep(delay)
    finally:
        await engine.dispose()
