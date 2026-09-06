# Единая точка запуска стека. Все проверки — в контейнерах, окружение идентично проду.
COMPOSE       = docker compose --env-file .env -f docker-compose-local.yaml
COMPOSE_TLS   = $(COMPOSE) -f docker-compose-local.tls.yaml

.PHONY: up rag-up rag-up-tls down clean build test test-shifts test-lib lint tools migrate logs

up: ## периферия + миграции
	$(COMPOSE) up -d postgres redis keycloak mailpit
	$(COMPOSE) run --rm shifts-migrate

rag-up: up ## весь стек
	$(COMPOSE) up -d shifts-api shifts-worker shifts-cron web

rag-up-tls: ## весь стек с TLS-оверлеем и edge-nginx
	./scripts/gen-dev-pki.sh
	$(COMPOSE_TLS) up -d

build:
	$(COMPOSE) build

test: test-lib test-shifts

test-lib: ## тесты библиотеки в контейнере
	$(COMPOSE) --profile test run --rm sched_services_tests

test-shifts: ## тесты сервиса в контейнере
	$(COMPOSE) --profile test run --rm shifts_tests

e2e: ## e2e веб-клиента против живого стека (E2E_BASE_URL, E2E_USERNAME, E2E_PASSWORD)
	cd web/e2e && uv run --extra '' playwright install chromium && uv run pytest

lint: ## ruff + mypy в контейнере
	$(COMPOSE) --profile test run --rm shifts_tests sh -c "ruff check . && ruff format --check . && mypy src"
	$(COMPOSE) --profile test run --rm sched_services_tests sh -c "ruff check . && ruff format --check . && mypy sched_services"

migrate:
	$(COMPOSE) run --rm shifts-migrate

tools: ## Prometheus + Grafana
	$(COMPOSE) --profile tools up -d prometheus grafana

logs:
	$(COMPOSE) logs -f --tail=200

down:
	$(COMPOSE) --profile test --profile tools down

clean: ## с томами
	$(COMPOSE) --profile test --profile tools down -v --remove-orphans
