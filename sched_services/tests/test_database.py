"""Integration: реальный PostgreSQL. Тестовая таблица создаётся DDL: у библиотеки нет доменных миграций."""

from uuid import UUID

import pytest
from pydantic import BaseModel
from sqlalchemy import String, text
from sqlalchemy.orm import Mapped, mapped_column

from sched_services.database import Base, BaseRepository, DatabaseManager, TimestampMixin, UnitOfWork, uuid_pk
from sched_services.database.uow import TENANT_SETTING

pytestmark = pytest.mark.integration


class Widget(TimestampMixin, Base):
    __tablename__ = "lib_test_widgets"
    id: Mapped[UUID] = uuid_pk()
    name: Mapped[str] = mapped_column(String(50))


class CreateWidget(BaseModel):
    name: str


class UpdateWidget(BaseModel):
    name: str | None = None


class WidgetRepository(BaseRepository[Widget, CreateWidget, UpdateWidget]):
    model = Widget


class WidgetUoW(UnitOfWork):
    @property
    def widgets(self) -> WidgetRepository:
        return self.repository(WidgetRepository)


@pytest.fixture(autouse=True)
async def _schema(db: DatabaseManager):
    async with db.engine.begin() as conn:
        await conn.run_sync(Widget.__table__.create, checkfirst=True)
        await conn.execute(text("TRUNCATE lib_test_widgets"))


async def test_ping_and_pool_status(db: DatabaseManager):
    assert await db.ping() is True
    assert db.pool_status() == (0, 0)
    broken = DatabaseManager("postgresql+asyncpg://nobody:x@127.0.0.1:1/none", use_null_pool=True)
    assert await broken.ping() is False
    await broken.aclose()
    pooled = DatabaseManager("postgresql+asyncpg://nobody:x@127.0.0.1:1/none", pool_size=3, max_overflow=2)
    assert pooled.pool_status() == (0, 5)
    await pooled.aclose()


async def test_commit_rollback_and_one_shot(db: DatabaseManager):
    async with WidgetUoW.from_db(db) as uow:
        created = await uow.widgets.create(CreateWidget(name="a"))
        assert isinstance(created.id, UUID)
    with pytest.raises(RuntimeError, match="вне async with"):
        _ = uow.session
    with pytest.raises(RuntimeError, match="одноразовый"):
        async with uow:
            pass
    with pytest.raises(ValueError, match="boom"):
        async with WidgetUoW.from_db(db) as uow2:
            await uow2.widgets.create(CreateWidget(name="b"))
            raise ValueError("boom")
    async with WidgetUoW.from_db(db) as uow3:
        assert [w.name for w in await uow3.widgets.get_all()] == ["a"]


async def test_repository_crud_and_limits(db: DatabaseManager):
    async with WidgetUoW.from_db(db) as uow:
        w = await uow.widgets.create(CreateWidget(name="x"))
        assert (await uow.widgets.find_one(name="x")) is not None
        assert await uow.widgets.find_one(name="nope") is None
        updated = await uow.widgets.update(w.id, UpdateWidget(name="y"))
        assert updated is not None and updated.name == "y"
        assert await uow.widgets.update(UUID(int=0), UpdateWidget(name="z")) is None
        assert await uow.widgets.get_all(limit=1000) == [w]
        for bad in ({"limit": 0}, {"limit": 1001}, {"offset": -1}):
            with pytest.raises(ValueError):
                await uow.widgets.get_all(**bad)
        assert await uow.widgets.delete(w.id) is True
        assert await uow.widgets.delete(w.id) is False


async def test_savepoint_and_tenant_context(db: DatabaseManager):
    org = UUID(int=42)
    async with WidgetUoW.from_db(db, organization_id=org, bypass_rls=True) as uow:
        assert uow.organization_id == org
        setting = (await uow.session.execute(text(f"SELECT current_setting('{TENANT_SETTING}', true)"))).scalar()
        assert setting == str(org)
        bypass = (await uow.session.execute(text("SELECT current_setting('app.bypass_rls', true)"))).scalar()
        assert bypass == "on"
        await uow.widgets.create(CreateWidget(name="kept"))
        await uow.savepoint()
        await uow.widgets.create(CreateWidget(name="dropped"))
        await uow.rollback_to_savepoint()
        with pytest.raises(RuntimeError, match="savepoint"):
            await uow.rollback_to_savepoint()
    async with WidgetUoW.from_db(db) as uow2:
        assert [w.name for w in await uow2.widgets.get_all()] == ["kept"]
