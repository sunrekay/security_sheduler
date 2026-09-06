"""BaseRepository: CRUD в select-стиле 2.0; кастомные выборки — методами наследника."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from sched_services.database.base import Base

MAX_LIMIT = 1000


class BaseRepository[ModelT: Base, CreateT: BaseModel, UpdateT: BaseModel]:
    """Репозиторий одной модели; лимит выборки жёсткий — без silent truncation."""

    model: type[ModelT]

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create(self, dto: CreateT) -> ModelT:
        obj = self.model(**dto.model_dump(exclude_unset=True))
        self._session.add(obj)
        await self._session.flush()
        await self._session.refresh(obj)  # server_default-колонки видны сразу, без второго запроса caller'а
        return obj

    async def get_by_id(self, id_: UUID) -> ModelT | None:
        return await self._session.get(self.model, id_)

    async def find_one(self, **filters: Any) -> ModelT | None:
        stmt = select(self.model).filter_by(**filters).limit(1)
        return (await self._session.execute(stmt)).scalars().first()

    async def get_all(self, *, limit: int = 100, offset: int = 0) -> list[ModelT]:
        if not 1 <= limit <= MAX_LIMIT:
            raise ValueError(f"limit вне диапазона 1..{MAX_LIMIT}")
        if offset < 0:
            raise ValueError("offset не может быть отрицательным")
        stmt = select(self.model).limit(limit).offset(offset)
        return list((await self._session.execute(stmt)).scalars().all())

    async def update(self, id_: UUID, dto: UpdateT) -> ModelT | None:
        obj = await self.get_by_id(id_)
        if obj is None:
            return None
        for field, value in dto.model_dump(exclude_unset=True).items():
            setattr(obj, field, value)
        await self._session.flush()
        return obj

    async def delete(self, id_: UUID) -> bool:
        obj = await self.get_by_id(id_)
        if obj is None:
            return False
        await self._session.delete(obj)
        await self._session.flush()
        return True
