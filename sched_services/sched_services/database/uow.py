"""UnitOfWork — транзакционная граница. One-shot: после выхода session недоступна."""

from __future__ import annotations

from typing import Any, Self
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, AsyncSessionTransaction, async_sessionmaker

from sched_services.database.session import DatabaseManager

TENANT_SETTING = "app.organization_id"
BYPASS_SETTING = "app.bypass_rls"


class UnitOfWork:
    """async with → commit при выходе, rollback при исключении; RLS-контекст выставляется SET LOCAL."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        organization_id: UUID | None = None,
        bypass_rls: bool = False,
    ) -> None:
        self._factory = session_factory
        self._organization_id = organization_id
        self._bypass_rls = bypass_rls
        self._session: AsyncSession | None = None
        self._tx: AsyncSessionTransaction | None = None
        self._savepoint: AsyncSessionTransaction | None = None
        self._state = "new"
        self._repos: dict[type, Any] = {}

    @classmethod
    def from_db(cls, db: DatabaseManager, **kwargs: Any) -> Self:
        return cls(db.session_factory, **kwargs)

    @property
    def organization_id(self) -> UUID | None:
        return self._organization_id

    @property
    def session(self) -> AsyncSession:
        if self._state != "active" or self._session is None:
            raise RuntimeError("UnitOfWork не активен: доступ к session вне async with")
        return self._session

    async def __aenter__(self) -> Self:
        if self._state != "new":
            raise RuntimeError("UnitOfWork одноразовый: создайте новый экземпляр")
        self._state = "active"
        self._session = self._factory()
        self._tx = await self._session.begin()
        await self._apply_context()
        return self

    async def _apply_context(self) -> None:
        session = self.session
        if self._organization_id is not None:
            await session.execute(select(func.set_config(TENANT_SETTING, str(self._organization_id), True)))
        if self._bypass_rls:
            await session.execute(select(func.set_config(BYPASS_SETTING, "on", True)))

    async def __aexit__(self, exc_type: object, exc: object, tb: object) -> None:
        session = self.session
        try:
            if exc_type is None:
                await session.commit()
            else:
                await session.rollback()
        finally:
            await session.close()
            self._session = None
            self._tx = None
            self._state = "closed"

    async def savepoint(self) -> None:
        self._savepoint = await self.session.begin_nested()

    async def rollback_to_savepoint(self) -> None:
        if self._savepoint is None:
            raise RuntimeError("savepoint не создан")
        await self._savepoint.rollback()
        self._savepoint = None

    def repository(self, repo_cls: type[Any]) -> Any:
        """Ленивый репозиторий, привязанный к актуальной session; кэш на экземпляр UoW."""
        repo = self._repos.get(repo_cls)
        if repo is None:
            repo = repo_cls(self.session)
            self._repos[repo_cls] = repo
        return repo
