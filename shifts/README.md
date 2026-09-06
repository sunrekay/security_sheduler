# shifts

Статус: DRAFT · Владелец: @vkorostylev · Обновлено: 2026-09-06 · Ревью каждые: 180 дней

Читатель — разработчик сервиса. Сервис графика постов и экипажей, подтверждения смен и поиска замены: один
репозиторий, три процесса — `shifts-api` (`main.py`), `shifts-worker` (`python -m src.worker.main`),
`shifts-cron` (`python -m src.cron.run <job>`). Документация — [docs/shifts](../docs/shifts/README.md).

## Быстрый старт

```bash
uv sync --extra tests
export POSTGRES_DSN=postgresql+asyncpg://shifts_app:pw@localhost:5432/shifts PYTHONPATH=../sched_services
uv run alembic upgrade head
uv run pytest -m unit          # без периферии
make test-shifts               # из родителя, в контейнере
```

## Структура

`src/app.py` и `src/composition.py` — приложение и composition root; `src/api/` — тонкие роутеры, DI, маппинг
ошибок; `src/services/` — бизнес-слой по модулям `tenancy`, `staffing`, `outreach`, `channels`,
`reporting`; `src/db/` — модели, DTO, репозитории, UnitOfWork; `src/worker/` — обработчик outbox;
`src/cron/` — задания; `migrations/` — Alembic.
