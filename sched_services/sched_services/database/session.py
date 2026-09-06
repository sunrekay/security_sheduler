"""DatabaseManager: engine, session_factory, пул. Один на процесс."""

from __future__ import annotations

import ssl
from typing import Any

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool


class DatabaseManager:
    """Фасад над async engine; параметры пула подбираются под сервис."""

    def __init__(
        self,
        dsn: str,
        *,
        pool_size: int = 10,
        max_overflow: int = 5,
        pool_timeout_seconds: int = 5,
        statement_timeout_ms: int = 5000,
        ssl_context: ssl.SSLContext | None = None,
        use_null_pool: bool = False,
        echo: bool = False,
    ) -> None:
        connect_args: dict[str, Any] = {"server_settings": {"statement_timeout": str(statement_timeout_ms)}}
        if ssl_context is not None:
            connect_args["ssl"] = ssl_context
        kwargs: dict[str, Any] = {"echo": echo, "connect_args": connect_args}
        if use_null_pool:
            kwargs["poolclass"] = NullPool
        else:
            kwargs.update(
                pool_size=pool_size,
                max_overflow=max_overflow,
                pool_timeout=pool_timeout_seconds,
                pool_pre_ping=True,
                pool_recycle=1800,
            )
        self.engine: AsyncEngine = create_async_engine(dsn, **kwargs)
        self.session_factory: async_sessionmaker[AsyncSession] = async_sessionmaker(
            self.engine, expire_on_commit=False, autoflush=False
        )
        self._pool_size = 0 if use_null_pool else pool_size + max_overflow

    async def ping(self) -> bool:
        try:
            async with self.engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
        except (OSError, SQLAlchemyError):
            return False
        return True

    def pool_status(self) -> tuple[int, int]:
        """(занято, максимум) для метрик пула; NullPool отдаёт (0, 0)."""
        pool = self.engine.pool
        checked_out = getattr(pool, "checkedout", None)
        in_use = int(checked_out()) if callable(checked_out) else 0
        return in_use, self._pool_size

    async def aclose(self) -> None:
        await self.engine.dispose()
