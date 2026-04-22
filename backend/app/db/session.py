"""
Async SQLAlchemy engine and session factory.

Pool settings
-------------
pool_size       – persistent connections kept alive (10 is reasonable for a
                  4-core API pod; scale with CPU/DB plan)
max_overflow    – extra connections allowed under burst load
pool_pre_ping   – issue a cheap "SELECT 1" before handing a connection back
                  from the pool, which detects stale connections (e.g. after
                  a database restart) without surfacing errors to users
pool_recycle    – force-close connections older than N seconds.  PostgreSQL's
                  default `idle_in_transaction_session_timeout` is 8 h (28 800 s);
                  recycling at 1 800 s (30 min) gives a safety margin and
                  avoids "SSL connection has been closed unexpectedly" errors
                  in long-lived processes
"""
from typing import AsyncGenerator

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import settings

engine = create_async_engine(
    settings.DATABASE_URL,
    echo=settings.DEBUG,
    pool_pre_ping=True,
    pool_size=10,
    max_overflow=20,
    pool_recycle=1800,
    pool_timeout=30,
)

AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
    autocommit=False,
)


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """
    FastAPI dependency that yields a transactional database session.

    Commits on clean exit, rolls back on any unhandled exception, and
    always closes the session so the connection is returned to the pool.
    """
    async with AsyncSessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()
