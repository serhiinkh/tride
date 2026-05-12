.PHONY: help install up down migrate reset-db seed-admin dev api worker web build typecheck skills smoke unit eval

# Shared dev admin — used by `make seed-admin` AND by the smoke-test fixtures so
# both can coexist on the same DB. Override via env or `make seed-admin EMAIL=… PASSWORD=…`.
TRIDE_ADMIN_EMAIL    ?= admin@example.com
TRIDE_ADMIN_PASSWORD ?= tride-admin-password-12345
TRIDE_API_URL        ?= http://127.0.0.1:8000

# Auto-load .env so targets that cd into a subdir still see DATABASE_URL etc.
ifneq (,$(wildcard .env))
include .env
export
endif

help:
	@echo "Targets:"
	@echo "  make install    uv sync + pnpm install + restore agent skills"
	@echo "  make skills     Restore agent skills from skills-lock.json"
	@echo "  make up         Start Postgres + Redis (docker compose)"
	@echo "  make down       Stop Postgres + Redis"
	@echo "  make migrate    Run alembic migrations"
	@echo "  make reset-db   DESTRUCTIVE: drop public schema + re-migrate from scratch"
	@echo "  make seed-admin Create the shared dev admin (idempotent; needs make dev running)"
	@echo "  make dev        Start API with autoreload (depends on: up, migrate)"
	@echo "  make api        Alias for make dev"
	@echo "  make worker     Start the worker"
	@echo "  make web        Start Vite dev server on :5173"
	@echo "  make build      pnpm turbo build"
	@echo "  make typecheck  pnpm turbo typecheck"
	@echo "  make smoke      Run smoke tests against the running stack (needs make dev + make worker)"
	@echo "  make unit       Run pure unit tests (no running stack required)"
	@echo "  make eval       Run agent eval suite — see tests/eval/questions.yaml (needs make dev + a project)"

install:
	uv sync
	pnpm install
	$(MAKE) skills

skills:
	npx -y skills experimental_install

up:
	docker compose up -d

down:
	docker compose down

migrate:
	cd python-packages/engine && uv run alembic upgrade head

# Wipes ALL data. Use when you need a fresh users/projects/etc. state during dev.
reset-db:
	docker compose exec -T postgres psql -U rag -d rag -c "DROP SCHEMA public CASCADE; CREATE SCHEMA public; GRANT ALL ON SCHEMA public TO rag; GRANT ALL ON SCHEMA public TO public;"
	$(MAKE) migrate

# Ensures the shared dev admin exists. Idempotent:
#  1. Try login → 200 means user exists with these creds; done.
#  2. Else try register → 201 means we bootstrapped the first admin; done.
#  3. Else fail with the underlying status (403 = different admin, 401 wrong pw, etc.)
seed-admin:
	@echo "Seeding admin: $(TRIDE_ADMIN_EMAIL)"
	@login_status=$$(curl -s -o /dev/null -w "%{http_code}" -X POST "$(TRIDE_API_URL)/v1/auth/login" \
		-H "Content-Type: application/json" \
		-d '{"email":"$(TRIDE_ADMIN_EMAIL)","password":"$(TRIDE_ADMIN_PASSWORD)"}'); \
	if [ "$$login_status" = "200" ]; then \
		echo "  already exists (login OK)"; exit 0; \
	fi; \
	if [ "$$login_status" = "000" ]; then \
		echo "  API not reachable at $(TRIDE_API_URL). is 'make dev' running?"; exit 1; \
	fi; \
	register_status=$$(curl -s -o /dev/null -w "%{http_code}" -X POST "$(TRIDE_API_URL)/v1/auth/register" \
		-H "Content-Type: application/json" \
		-d '{"email":"$(TRIDE_ADMIN_EMAIL)","password":"$(TRIDE_ADMIN_PASSWORD)","name":"Tride Admin"}'); \
	case "$$register_status" in \
		201) echo "  created. login with $(TRIDE_ADMIN_EMAIL) / $(TRIDE_ADMIN_PASSWORD)" ;; \
		403) echo "  bootstrap blocked: a different admin already exists (login returned $$login_status)."; \
		     echo "  use 'make reset-db' to wipe, or pick a different TRIDE_ADMIN_EMAIL."; exit 1 ;; \
		409) echo "  user with this email exists but the configured password doesn't match"; exit 1 ;; \
		*)   echo "  unexpected register status $$register_status (login was $$login_status)"; exit 1 ;; \
	esac

dev: up migrate
	uv run --package api uvicorn api.main:app --reload --host 0.0.0.0 --port 8000

api: dev

worker:
	uv run --package worker python -m worker.main

web:
	pnpm --filter @rag/web dev

build:
	pnpm turbo build

typecheck:
	pnpm turbo typecheck

smoke:
	uv run --group dev pytest tests/smoke/ -v

unit:
	uv run --group dev pytest tests/unit/ -v

# End-to-end agent eval. Drives the live API with a curated question
# set, scores answers via deterministic checks + LLM-as-judge, and
# writes results to tests/eval/results-<ts>.json for diff/trend.
# Edit tests/eval/questions.yaml to match your project corpus.
eval:
	uv run --group dev python tests/eval/run_eval.py
