.PHONY: help install up down migrate dev api worker web build typecheck

# Auto-load .env so targets that cd into a subdir still see DATABASE_URL etc.
ifneq (,$(wildcard .env))
include .env
export
endif

help:
	@echo "Targets:"
	@echo "  make install    uv sync + pnpm install"
	@echo "  make up         Start Postgres + Redis (docker compose)"
	@echo "  make down       Stop Postgres + Redis"
	@echo "  make migrate    Run alembic migrations"
	@echo "  make dev        Start API with autoreload (depends on: up, migrate)"
	@echo "  make api        Alias for make dev"
	@echo "  make worker     Start the worker"
	@echo "  make web        Start Vite dev server on :5173"
	@echo "  make build      pnpm turbo build"
	@echo "  make typecheck  pnpm turbo typecheck"

install:
	uv sync
	pnpm install

up:
	docker compose up -d

down:
	docker compose down

migrate:
	cd python-packages/engine && uv run alembic upgrade head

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
