FROM python:3.12-slim AS base
# venv вне /app: в тестах исходники монтируются поверх /app, хостовый .venv не мешает
ENV PYTHONUNBUFFERED=1 UV_LINK_MODE=copy UV_PROJECT_ENVIRONMENT=/opt/venv PATH="/opt/venv/bin:$PATH" PYTHONPATH=/data/sched_services
RUN apt-get update && apt-get install -y --no-install-recommends cron && rm -rf /var/lib/apt/lists/*
COPY --from=ghcr.io/astral-sh/uv:0.5 /uv /usr/local/bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-install-project --no-dev
COPY . .
RUN chmod +x deploy/cron/*.sh
EXPOSE 8000
CMD ["python", "main.py"]

FROM base AS test
RUN uv sync --frozen --no-install-project --extra tests
CMD ["pytest", "-p", "no:cacheprovider"]
