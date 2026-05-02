.PHONY: help install up down migrate reset-db dev api worker web build typecheck skills smoke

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
	@echo "  make dev        Start API with autoreload (depends on: up, migrate)"
	@echo "  make api        Alias for make dev"
	@echo "  make worker     Start the worker"
	@echo "  make web        Start Vite dev server on :5173"
	@echo "  make build      pnpm turbo build"
	@echo "  make typecheck  pnpm turbo typecheck"
	@echo "  make smoke      Run smoke tests against the running stack (needs make dev + make worker)"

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
