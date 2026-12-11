from collections.abc import AsyncGenerator

import pytest_asyncio
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool

from app.core.config import settings
from app.core.database import engine as app_db_engine
from app.services.embeddings import embedding_service
from app.services.rag_engine import rag_orchestrator


@pytest_asyncio.fixture(autouse=True, loop_scope="function")
async def _cleanup_shared_async_clients() -> AsyncGenerator[None, None]:
    """Dispose singleton DB pool and close Gemini async clients before function loop closes."""
    yield
    await app_db_engine.dispose()
    if embedding_service._client is not None:
        await embedding_service._client.aio.aclose()
        embedding_service._client = None
    if rag_orchestrator._client is not None:
        await rag_orchestrator._client.aio.aclose()
        rag_orchestrator._client = None


@pytest_asyncio.fixture
async def test_engine() -> AsyncGenerator[AsyncEngine, None]:
    """Function-scoped async engine using NullPool to avoid cross-loop connection leakage."""
    engine = create_async_engine(
        settings.DATABASE_URL,
        poolclass=NullPool,
    )
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture
async def test_session(test_engine: AsyncEngine) -> AsyncGenerator[AsyncSession, None]:
    """Function-scoped async session for integration tests."""
    async_session = async_sessionmaker(
        bind=test_engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )
    async with async_session() as session:
        yield session
        await session.rollback()
