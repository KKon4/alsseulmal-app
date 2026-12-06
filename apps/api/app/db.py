"""DB 엔진·세션. 요청마다 AsyncSession 하나, 트랜잭션은 서비스 함수 단위."""

from collections.abc import AsyncIterator

from sqlalchemy import create_engine, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from app.settings import get_settings

_engine: AsyncEngine | None = None
_sessionmaker: async_sessionmaker[AsyncSession] | None = None


def get_engine() -> AsyncEngine:
    global _engine, _sessionmaker
    if _engine is None:
        # hide_parameters: 예외 로그에 바인딩 값(원문 n-gram 등)이 남지 않게
        s = get_settings()
        _engine = create_async_engine(
            s.DATABASE_URL,
            pool_pre_ping=True,
            hide_parameters=True,
            pool_size=s.DB_POOL_SIZE,
            max_overflow=s.DB_MAX_OVERFLOW,
        )
        _sessionmaker = async_sessionmaker(_engine, expire_on_commit=False)
    return _engine


def get_sessionmaker() -> async_sessionmaker[AsyncSession]:
    get_engine()
    assert _sessionmaker is not None
    return _sessionmaker


async def get_db() -> AsyncIterator[AsyncSession]:
    async with get_sessionmaker()() as session:
        yield session


async def ping() -> bool:
    try:
        async with get_engine().connect() as conn:
            await conn.execute(text("SELECT 1"))
        return True
    except Exception:
        return False


def count_terms_sync() -> int:
    """dev-start.sh가 '시드가 비었는지' 확인할 때 쓴다. 테이블이 없으면 0."""
    eng = create_engine(get_settings().DATABASE_URL)
    try:
        with eng.connect() as conn:
            return int(conn.execute(text("SELECT count(*) FROM slang_terms")).scalar() or 0)
    except Exception:
        return 0
    finally:
        eng.dispose()
