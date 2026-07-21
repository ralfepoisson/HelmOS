"""Database manager and async session factory."""

from collections.abc import AsyncIterator

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)


class DatabaseManager:
    """Owns the async SQLAlchemy engine and session factory."""

    def __init__(
        self,
        settings,
        *,
        database_url_override: str | None = None,
        expected_schema: str | None = None,
    ):
        self._settings = settings
        self.expected_schema = expected_schema or settings.runtime_database_schema
        self.engine: AsyncEngine = create_async_engine(
            database_url_override or settings.database_url,
            future=True,
            pool_pre_ping=True,
        )
        self.session_factory = async_sessionmaker(
            self.engine,
            expire_on_commit=False,
            class_=AsyncSession,
        )

    async def initialize(self) -> None:
        """Validate connectivity and the configured schema without mutating the database."""

        async with self.engine.begin() as conn:
            await conn.execute(text("SELECT 1"))
            result = await conn.execute(text("SELECT current_schema()"))
            actual_schema = result.scalar_one()
            if actual_schema != self.expected_schema:
                raise RuntimeError(
                    f"Database expected schema '{self.expected_schema}' but connected to "
                    f"'{actual_schema}'."
                )

    async def check_connection(self) -> None:
        """Check connectivity and schema selection for readiness probes."""

        await self.initialize()

    async def dispose(self) -> None:
        """Dispose the engine cleanly."""

        await self.engine.dispose()

    async def session(self) -> AsyncIterator[AsyncSession]:
        """Yield an async database session."""

        async with self.session_factory() as session:
            yield session
