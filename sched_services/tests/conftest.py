"""Периферия из compose не мокается: PG и Redis реальные, база на xdist-воркер. Без env — integration skip."""

from __future__ import annotations

import os
from collections.abc import AsyncIterator

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from sched_services.database import DatabaseManager
from sched_services.redis import RedisManager

WORKER = os.environ.get("PYTEST_XDIST_WORKER", "main")


def _template() -> str | None:
    return os.environ.get("TEST_DATABASE_TEMPLATE")


@pytest.fixture(scope="session")
def test_db_name() -> str:
    return f"sched_lib_test_{WORKER}"


@pytest_asyncio.fixture(scope="session", loop_scope="session")
async def test_db_url(test_db_name: str) -> AsyncIterator[str]:
    template = _template()
    if template is None:
        pytest.skip("TEST_DATABASE_TEMPLATE не задан — integration-тесты требуют PostgreSQL из compose")
    admin = create_async_engine(template.format(db="shifts"), isolation_level="AUTOCOMMIT")
    async with admin.connect() as conn:
        await conn.execute(
            text("SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = :n"), {"n": test_db_name}
        )
        await conn.execute(text(f'DROP DATABASE IF EXISTS "{test_db_name}"'))
        await conn.execute(text(f'CREATE DATABASE "{test_db_name}"'))
    yield template.format(db=test_db_name)
    async with admin.connect() as conn:
        await conn.execute(
            text("SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = :n"), {"n": test_db_name}
        )
        await conn.execute(text(f'DROP DATABASE IF EXISTS "{test_db_name}"'))
    await admin.dispose()


@pytest_asyncio.fixture
async def db(test_db_url: str) -> AsyncIterator[DatabaseManager]:
    # NullPool: engine привязан к текущему event loop, иначе xdist-воркеры копят asyncpg-handle'ы
    manager = DatabaseManager(test_db_url, use_null_pool=True)
    yield manager
    await manager.aclose()


@pytest_asyncio.fixture
async def redis() -> AsyncIterator[RedisManager]:
    url = os.environ.get("REDIS_URL")
    if url is None:
        pytest.skip("REDIS_URL не задан — integration-тесты требуют Redis из compose")
    manager = RedisManager(url)
    yield manager
    await manager.aclose()


@pytest.fixture
def key_prefix() -> str:
    return f"test:{WORKER}:"
