.PHONY: help dev api worker web up down migrate install

help:
	@echo "Targets:"
	@echo "  make install   Install Python deps via uv"
	@echo "  make up        Start Postgres + Redis (docker compose)"
	@echo "  make down      Stop Postgres + Redis"
	@echo "  make migrate   Run alembic migrations"
	@echo "  make dev       Start API with autoreload (depends on: up, migrate)"
	@echo "  make worker    Start the ingestion worker"
	@echo "  make web       Start the Vite dev server"

install:
	uv sync

up:
	docker compose up -d

down:
	docker compose down

migrate:
	uv run alembic upgrade head

dev: up migrate
	uv run uvicorn app.main:app --reload --host 0.0.0.0 --port 8000

worker:
	uv run python -m app.worker

web:
	cd web && npm run dev
