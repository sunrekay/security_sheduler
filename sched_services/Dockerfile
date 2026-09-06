FROM python:3.12-slim AS base
# venv вне /app: исходники монтируются поверх /app в тестах; /lib нельзя — это системный каталог Debian
ENV PYTHONUNBUFFERED=1 UV_LINK_MODE=copy UV_PROJECT_ENVIRONMENT=/opt/venv PATH="/opt/venv/bin:$PATH"
COPY --from=ghcr.io/astral-sh/uv:0.5 /uv /usr/local/bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --extra tests --no-install-project
ENV PYTHONPATH=/app
COPY . .
CMD ["pytest", "-p", "no:cacheprovider"]
