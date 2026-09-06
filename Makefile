# Единая точка запуска стека (стандарт prod-scope-python, repo-structure.md). Все проверки — в контейнерах.
COMPOSE     = docker compose --env-file .env -f docker-compose.yaml
COMPOSE_TLS = $(COMPOSE) -f docker-compose.tls.yaml
COMPOSE_DEV = $(COMPOSE) -f docker-compose.dev.yaml
COMPOSE_ALL = $(COMPOSE) -f docker-compose.tls.yaml -f docker-compose.dev.yaml --profile test --profile tools  # все файлы: down/clean видят каждый сервис и том

.PHONY: env-init help dev prod cert cert-renew up stack-up stack-up-tls dev-up dev-seed dev-logs dev-down build test test-shifts test-sched-services lint e2e migrate tools logs down clean

.DEFAULT_GOAL := help

help: ## список команд
	@grep -E '^[a-zA-Z_-]+:.*## ' $(MAKEFILE_LIST) | sed 's/:.*## /\t/' | sort | column -t -s $$'\t'

dev: ## всё одной командой: .env, образы, периферия, миграции, dev-режим, демо-данные, адреса и логины
	./scripts/dev-start.sh

env-init: ## .env для сервера: make env-init DOMAIN=scheduler.example.ru EMAIL=you@example.ru (домен, почта, случайные секреты)
	./scripts/env-init.sh "$(DOMAIN)" "$(EMAIL)"

prod: ## сервер с доменом одной командой: проверка .env, PKI, сертификат Let's Encrypt, образы, стек за edge
	./scripts/prod-start.sh

cert: ## выпустить сертификат Let's Encrypt для PUBLIC_ORIGIN (edge остановлен, порт 80 свободен)
	@set -a; . ./.env; set +a; ./scripts/cert.sh issue "$${PUBLIC_ORIGIN#https://}" "$$LETSENCRYPT_EMAIL"

cert-renew: ## продлить сертификат через webroot edge и перечитать nginx (в cron сервера раз в сутки)
	./scripts/cert.sh renew

up: ## только периферия + миграции
	$(COMPOSE) up -d --wait postgres redis keycloak mailpit
	$(COMPOSE) run --rm shifts-migrate

stack-up: up ## весь стек: api :8000, worker, cron, web :8080
	$(COMPOSE) up -d shifts-api shifts-worker shifts-cron web

stack-up-tls: ## весь стек с TLS-оверлеем: снаружи только edge-nginx https://localhost
	./scripts/gen-dev-pki.sh
	$(COMPOSE_TLS) up -d --remove-orphans

dev-up: up ## dev-режим: исходники смонтированы, перезапуск при правке, web — Vite :5174 (edge не участвует)
	$(COMPOSE_DEV) up -d --remove-orphans shifts-api shifts-worker shifts-cron web

dev-seed: ## демо-организация на стенде: demo.* / demo2026
	$(COMPOSE_DEV) run --rm -T shifts-cron python -m src.cron.run seed_demo --slug demo --name Демо --demo-password demo2026

dev-logs: ## логи dev-контейнеров
	$(COMPOSE_DEV) logs -f --tail 100 shifts-api shifts-worker shifts-cron web

dev-down: ## остановить dev-контейнеры приложения, периферия остаётся
	$(COMPOSE_DEV) stop shifts-api shifts-worker shifts-cron web

build: ## собрать образы сервисов и тестов
	$(COMPOSE) --profile test build

test: test-sched-services test-shifts ## все тесты в контейнерах

test-sched-services: ## тесты библиотеки в контейнере
	$(COMPOSE) --profile test run --rm sched-services-tests

test-shifts: ## тесты сервиса в контейнере
	$(COMPOSE) --profile test run --rm shifts-tests

lint: ## ruff + mypy в контейнерах
	$(COMPOSE) --profile test run --rm shifts-tests sh -c "ruff check . && ruff format --check . && mypy src"
	$(COMPOSE) --profile test run --rm sched-services-tests sh -c "ruff check . && ruff format --check . && mypy sched_services"

e2e: ## e2e веб-клиента против живого стека (E2E_BASE_URL, E2E_USERNAME, E2E_PASSWORD)
	cd web/e2e && uv run --extra '' playwright install chromium && uv run pytest

migrate: ## миграции Alembic
	$(COMPOSE) run --rm shifts-migrate

tools: ## Prometheus :9090 + Grafana :3000
	$(COMPOSE) --profile tools up -d prometheus grafana

logs: ## логи всего стека
	$(COMPOSE) logs -f --tail 100

down: ## остановить стек
	$(COMPOSE_ALL) down --remove-orphans

clean: ## остановить стек и удалить тома (данные!)
	$(COMPOSE_ALL) down -v --remove-orphans
