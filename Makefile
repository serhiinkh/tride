.PHONY: help install install-gcp gcp up down migrate reset-db seed-admin dev api worker web build typecheck lint skills smoke unit eval push push-parse deploy deploy-parse pause resume

# Shared dev admin — used by `make seed-admin` AND by the smoke-test fixtures so
# both can coexist on the same DB. Override via env or `make seed-admin EMAIL=… PASSWORD=…`.
TRIDE_ADMIN_EMAIL    ?= admin@example.com
TRIDE_ADMIN_PASSWORD ?= tride-admin-password-12345

# Current git commit SHA (short) — used as the image tag for cloud deploys.
GIT_SHA     := $(shell git rev-parse --short HEAD)
GCP_REGION  := us-central1

# Auto-load .env so targets that cd into a subdir still see DATABASE_URL etc.
# This is the SINGLE source of truth for ports — see docs/PORTS.md. To switch
# Tride's port digit, edit .env's four URLs and nothing else.
ifneq (,$(wildcard .env))
include .env
export
endif

# GCP_PROJECT is the canonical variable name used in all make targets.
# .env exposes it as GCP_PROJECT_ID; we alias it here so both names work.
GCP_PROJECT ?= $(GCP_PROJECT_ID)
PARSE_IMAGE  = us-central1-docker.pkg.dev/$(GCP_PROJECT)/tride/parse

# Sensible fallbacks if .env is missing (fresh clone before `cp .env.example .env`).
DATABASE_URL ?= postgresql+psycopg://tride:tride@localhost:15432/tride
REDIS_URL    ?= redis://localhost:16379/0
API_URL      ?= http://localhost:18000
WEB_URL      ?= http://localhost:15173
PARSE_SERVICE_URL ?= http://localhost:18081

# Derive the bare ports the dev servers + compose port mappings need.
# `lastword + subst` parses `proto://host:port[/path]` by splitting on `:` and
# taking the trailing chunk, then strips any `/...` suffix. No shell call —
# pure Make functions, fast and quotable.
API_PORT      := $(firstword $(subst /, ,$(lastword $(subst :, ,$(API_URL)))))
WEB_PORT      := $(firstword $(subst /, ,$(lastword $(subst :, ,$(WEB_URL)))))
PARSE_PORT    := $(firstword $(subst /, ,$(lastword $(subst :, ,$(PARSE_SERVICE_URL)))))
POSTGRES_PORT := $(firstword $(subst /, ,$(lastword $(subst :, ,$(DATABASE_URL)))))
REDIS_PORT    := $(firstword $(subst /, ,$(lastword $(subst :, ,$(REDIS_URL)))))
# Re-export the derived ports so docker compose's `${POSTGRES_PORT}` /
# `${REDIS_PORT}` / `${PARSE_PORT}` interpolations in docker-compose.yml see them.
export POSTGRES_PORT REDIS_PORT PARSE_PORT API_PORT WEB_PORT

# `seed-admin` curls the API; honor whatever .env said the API URL is.
TRIDE_API_URL ?= $(API_URL)

help:
	@echo "Targets:"
	@echo "  make install    uv sync + pnpm install + restore agent skills"
	@echo "  make install-gcp Run install, then interactively configure GCP deploy inputs"
	@echo "  make gcp        Interactively configure GCP deploy inputs"
	@echo "  make skills     Restore agent skills from skills-lock.json"
	@echo "  make up         Start Postgres + Redis + parse (docker compose)"
	@echo "  make down       Stop Postgres + Redis + parse"
	@echo "  make migrate    Run alembic migrations"
	@echo "  make reset-db   DESTRUCTIVE: drop public schema + re-migrate from scratch"
	@echo "  make seed-admin Create the shared dev admin (idempotent; needs make dev running)"
	@echo "  make dev        Start API with autoreload (depends on: up, migrate)"
	@echo "  make api        Alias for make dev"
	@echo "  make worker     Start the worker with autoreload"
	@echo "  make web        Start Vite dev server on $(WEB_URL)"
	@echo "  make build      pnpm turbo build"
	@echo "  make typecheck  pnpm turbo typecheck"
	@echo "  make lint       ruff check + ruff format --check"
	@echo "  make push       Build + push api and web images tagged with current git SHA ($(GIT_SHA))"
	@echo "  make deploy     push + terraform apply with that SHA as image_tag"
	@echo "  make smoke      Run smoke tests against the running stack (needs make dev + make worker)"
	@echo "  make unit       Run pure unit tests (no running stack required)"
	@echo "  make eval       Run agent eval suite — see tests/eval/questions.yaml (needs make dev + a project)"

install:
	uv sync
	pnpm install
	$(MAKE) skills

install-gcp: install gcp

gcp:
	python3 scripts/setup_gcp.py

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
	docker compose exec -T postgres psql -U tride -d tride -c "DROP SCHEMA public CASCADE; CREATE SCHEMA public; GRANT ALL ON SCHEMA public TO tride; GRANT ALL ON SCHEMA public TO public;"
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
	uv run --package api uvicorn api.main:app --reload --host 0.0.0.0 --port $(API_PORT)

api: dev

worker:
	uv run --package api watchfiles --filter python --sigint-timeout 5 --sigkill-timeout 5 'uv run --package worker python -m worker.main' apps/worker/src python-packages/engine/src

web:
	pnpm --filter @tride/web dev

build:
	pnpm turbo build

typecheck:
	pnpm turbo typecheck

lint:
	uv run --group dev ruff check .
	uv run --group dev ruff format --check .

push:
	@echo "Building and pushing images at commit $(GIT_SHA)..."
	gcloud builds submit \
	  --config=apps/api/cloudbuild.yaml \
	  --substitutions=_TAG=$(GIT_SHA) \
	  --project=$(GCP_PROJECT) .
	gcloud builds submit \
	  --config=apps/web/cloudbuild.yaml \
	  --substitutions=_TAG=$(GIT_SHA) \
	  --project=$(GCP_PROJECT) .

## Parse image changes rarely (Docling ML models baked in; ~3 GB build).
## Run separately so normal `make push` stays fast.
push-parse:
	@echo "Building and pushing parse image at commit $(GIT_SHA)..."
	gcloud builds submit \
	  --config=apps/parse/cloudbuild.yaml \
	  --substitutions=_TAG=$(GIT_SHA) \
	  --project=$(GCP_PROJECT) .

## Build, push, and redeploy only the parse service. Use when Docling or
## parse service code changes (changes rarely vs api/web).
deploy-parse: push-parse
	gcloud run deploy parse \
	  --image=$(PARSE_IMAGE):$(GIT_SHA) \
	  --region=us-central1 \
	  --project=$(GCP_PROJECT)

deploy: push
	cd infra/terraform/environments/dev && \
	  terraform apply -auto-approve \
	    -var image_tag=$(GIT_SHA) \
	    -var web_image_tag=$(GIT_SHA)

## Stop Cloud SQL + disable worker always-on CPU. Data is preserved; storage still billed.
pause:
	cd infra/terraform/environments/dev && \
	  terraform apply -auto-approve -var paused=true

## Resume Cloud SQL and restore worker always-on CPU.
resume:
	cd infra/terraform/environments/dev && \
	  terraform apply -auto-approve -var paused=false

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
