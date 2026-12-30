.PHONY: help install install-gcp gcp up down graph migrate accept-embedding-model reset-db seed-admin set-password dev api worker web docs export-openapi build typecheck lint skills smoke unit integration eval push push-parse push-inference push-embed push-private-inference deploy deploy-all deploy-api deploy-web deploy-parse deploy-inference deploy-embed apply-infra pause resume

# Local-only bootstrap admin used by `make seed-admin` and smoke/eval fixtures.
# Override with TRIDE_ADMIN_EMAIL / TRIDE_ADMIN_PASSWORD in your shell or .env.
TRIDE_ADMIN_EMAIL    ?= admin@example.com
TRIDE_ADMIN_PASSWORD ?= local-dev-admin-password

# Deploy image tag. Always include a timestamp so `make deploy` can publish and
# roll out uncommitted worktree changes without requiring a commit.
GIT_SHA       := $(shell git rev-parse --short HEAD)
# Shown on the System page. Ends in -dirty with uncommitted changes.
COMMIT        := $(shell git describe --always --dirty --abbrev=40 --exclude='*')
DEFAULT_DEPLOY_TAG := $(GIT_SHA)-$(shell date -u +%Y%m%d%H%M%S)
DEPLOY_TAG   ?= $(DEFAULT_DEPLOY_TAG)
TF_ENV_DIR    := infra/terraform/environments/dev
# The deployment that Terraform manages. Images must go to the same project and region.
tfvar = $(shell sed -nE 's/^$(1)[[:space:]]*=[[:space:]]*"([^"]+)".*/\1/p' $(TF_ENV_DIR)/terraform.tfvars 2>/dev/null)

# Auto-load .env so targets that cd into a subdir still see DATABASE_URL etc.
# This is the SINGLE source of truth for ports — see docs/PORTS.md. To switch
# Tride's port digit, edit .env's four URLs and nothing else.
ifneq (,$(wildcard .env))
include .env
export
endif

# Without Terraform settings, the project comes from GCP_PROJECT_ID in .env.
GCP_PROJECT ?= $(or $(call tfvar,project_id),$(GCP_PROJECT_ID))
GCP_REGION  ?= $(or $(call tfvar,region),us-central1)
# Builds run in the region too, and the uploaded source code stays there.
CLOUD_BUILD  = gcloud builds submit --region=$(GCP_REGION) --default-buckets-behavior=regional-user-owned-bucket
# Matches Terraform's var.env. Drives the models-bucket name passed to
# the inference Cloud Build (<project>-<env>-models).
GCP_ENV     ?= dev
IMAGE_PREFIX = $(GCP_REGION)-docker.pkg.dev/$(GCP_PROJECT)/tride
API_IMAGE    = $(IMAGE_PREFIX)/api:$(DEPLOY_TAG)
WEB_IMAGE    = $(IMAGE_PREFIX)/web:$(DEPLOY_TAG)
PARSE_IMAGE  = $(IMAGE_PREFIX)/parse:$(DEPLOY_TAG)
INFERENCE_IMAGE = $(IMAGE_PREFIX)/inference:$(DEPLOY_TAG)
EMBED_IMAGE     = $(IMAGE_PREFIX)/embed:$(DEPLOY_TAG)

# Default inference model. Override at the make-command line to switch
# models: `make deploy-inference INFERENCE_MODEL_REPO=meta-llama/Llama-3.3-70B-Instruct`.
# Must match var.inference_model_repo in infra/terraform/environments/dev/terraform.tfvars
# (or the variable default) so Cloud Run reads from the matching GCS prefix.
INFERENCE_MODEL_REPO ?= Qwen/Qwen2.5-72B-Instruct-AWQ

# Sensible fallbacks if .env is missing (fresh clone before `cp .env.example .env`).
DATABASE_URL ?= postgresql+psycopg://tride:tride@localhost:15432/tride
API_URL      ?= http://localhost:18000
WEB_URL      ?= http://localhost:15173
DOCS_URL     ?= http://localhost:15174
PARSE_SERVICE_URL ?= http://localhost:18081

# Derive the bare ports the dev servers + compose port mappings need.
# `lastword + subst` parses `proto://host:port[/path]` by splitting on `:` and
# taking the trailing chunk, then strips any `/...` suffix. No shell call —
# pure Make functions, fast and quotable.
API_PORT      := $(firstword $(subst /, ,$(lastword $(subst :, ,$(API_URL)))))
WEB_PORT      := $(firstword $(subst /, ,$(lastword $(subst :, ,$(WEB_URL)))))
DOCS_PORT     := $(firstword $(subst /, ,$(lastword $(subst :, ,$(DOCS_URL)))))
PARSE_PORT    := $(firstword $(subst /, ,$(lastword $(subst :, ,$(PARSE_SERVICE_URL)))))
POSTGRES_PORT := $(firstword $(subst /, ,$(lastword $(subst :, ,$(DATABASE_URL)))))
# Re-export the derived ports so docker compose's `${POSTGRES_PORT}` /
# `${PARSE_PORT}` interpolations in docker-compose.yml see them.
export POSTGRES_PORT PARSE_PORT API_PORT WEB_PORT DOCS_PORT

# `seed-admin` curls the API; honor whatever .env said the API URL is.
TRIDE_API_URL ?= $(API_URL)

help:
	@echo "Targets:"
	@echo "  make install    uv sync + pnpm install + restore agent skills"
	@echo "  make install-gcp Run install, then interactively configure GCP deploy inputs"
	@echo "  make gcp        Interactively configure GCP deploy inputs"
	@echo "  make gcp VERSION=0.1.0  Install a published version"
	@echo "  make skills     Restore agent skills from skills-lock.json"
	@echo "  make up         Start Postgres + parse (docker compose)"
	@echo "  make down       Stop Postgres + parse"
	@echo "  make graph      Start the optional graph database"
	@echo "  make migrate    Run alembic migrations"
	@echo "  make reset-db   DESTRUCTIVE: drop public schema + re-migrate from scratch"
	@echo "  make seed-admin Create the local dev admin (idempotent; needs make dev running)"
	@echo "  make set-password EMAIL=<email>  Set a user's password (recovery when sign-in uses a provider)"
	@echo "  make dev        Start API with autoreload (depends on: up, migrate)"
	@echo "  make api        Alias for make dev"
	@echo "  make worker     Start the worker with autoreload"
	@echo "  make web        Start Vite dev server on $(WEB_URL)"
	@echo "  make docs       Start Fumadocs dev server on $(DOCS_URL)"
	@echo "  make export-openapi Export the API contract for the documentation"
	@echo "  make build      pnpm turbo build"
	@echo "  make typecheck  pnpm turbo typecheck"
	@echo "  make lint       ruff check + ruff format --check"
	@echo "  make deploy     Build api+web+parse images tagged $(DEPLOY_TAG), then update Cloud Run"
	@echo "  make deploy-api Build api image tagged $(DEPLOY_TAG), then update api+agents+worker"
	@echo "  make deploy-web Build web image tagged $(DEPLOY_TAG), then update web"
	@echo "  make deploy-parse Build parse image tagged $(DEPLOY_TAG), then update parse"
	@echo "  make deploy-inference Build inference image tagged $(DEPLOY_TAG), then update inference"
	@echo "  make deploy-embed Build embedding image tagged $(DEPLOY_TAG), then update embed"
	@echo "  make push-private-inference Build inference+embed images as latest for first infra apply"
	@echo "  make apply-infra Apply Terraform infrastructure/config changes"
	@echo "  make smoke      Run smoke tests against the running stack (needs make dev + make worker)"
	@echo "  make unit       Run pure unit tests (no running stack required)"
	@echo "  make eval       Run agent eval suite — see tests/eval/questions.yaml (needs make dev + a project)"

install:
	uv sync
	pnpm install
	$(MAKE) skills

install-gcp: install gcp

gcp:
	@uv run --quiet --frozen --only-group setup python scripts/setup_gcp.py $(if $(findstring command,$(origin VERSION)),"$(VERSION)")

skills:
	npx -y skills experimental_install

up:
	docker compose up -d

down:
	docker compose down

# Optional graph database. Needs GRAPH_URL and GRAPH_PASSWORD in .env, see .env.example.
graph:
	docker compose --profile graph up -d graph

migrate:
	cd python-packages/engine && uv run alembic upgrade head

# Only when the configured embedding model has a new name but is the same model.
accept-embedding-model:
	uv run --package api python -m api.commands.accept_embedding_model

# Wipes ALL data. Use when you need a fresh users/projects/etc. state during dev.
reset-db:
	docker compose exec -T postgres psql -U tride -d tride -c "DROP SCHEMA IF EXISTS public CASCADE; CREATE SCHEMA public AUTHORIZATION tride; DROP EXTENSION IF EXISTS vector; CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public; GRANT ALL ON SCHEMA public TO tride; GRANT USAGE ON SCHEMA public TO public;"
	$(MAKE) migrate

# Ensures the local dev admin exists. Idempotent:
#  1. Try login → 200 means user exists with these creds; done.
#  2. Else try register → 201 means we bootstrapped the first admin; done.
#  3. Else fail with the underlying status (403 = different admin, 401 wrong pw, etc.)
seed-admin:
	@echo "Seeding admin: $(TRIDE_ADMIN_EMAIL)"
	@if curl -s "$(TRIDE_API_URL)/v1/auth/providers" | grep -q '"id"'; then \
		echo "  skipped: password sign-in is off while an identity provider (OIDC_*) is configured."; \
		echo "  the first provider sign-in becomes the admin."; exit 0; \
	fi; \
	login_status=$$(curl -s -o /dev/null -w "%{http_code}" -X POST "$(TRIDE_API_URL)/v1/auth/login" \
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
		201) echo "  created. login with $(TRIDE_ADMIN_EMAIL)" ;; \
		403) echo "  bootstrap blocked: a different admin already exists (login returned $$login_status)."; \
		     echo "  use 'make reset-db' to wipe, or pick a different TRIDE_ADMIN_EMAIL."; exit 1 ;; \
		409) echo "  user with this email exists but the configured password doesn't match"; exit 1 ;; \
		*)   echo "  unexpected register status $$register_status (login was $$login_status)"; exit 1 ;; \
	esac

# Break-glass: set a user's password from the server (D-041 recovery).
# Prompts for the password. Usage: make set-password EMAIL=admin@example.com
set-password:
	@test -n "$(EMAIL)" || (echo "usage: make set-password EMAIL=<email>"; exit 1)
	uv run --package api python -m api.commands.set_password "$(EMAIL)"

dev: up migrate
	TRIDE_COMMIT=$(COMMIT) uv run --package api uvicorn api.main:app --reload --timeout-graceful-shutdown 3 --host 127.0.0.1 --port $(API_PORT)

api: dev

worker:
	uv run --package api watchfiles --filter python --sigint-timeout 5 --sigkill-timeout 5 'uv run --package worker python -m worker.main' apps/worker/src python-packages/engine/src

web:
	pnpm --filter @tride/web dev

docs:
	corepack pnpm --filter @tride/docs dev

export-openapi:
	INTERNAL_JOBS_ONLY=false uv run --package api python scripts/export_openapi.py

build:
	pnpm turbo build

typecheck:
	pnpm turbo typecheck

lint:
	uv run --group dev ruff check .
	uv run --group dev ruff format --check .

push:
	@echo "Building and pushing api/web images with tag $(DEPLOY_TAG)..."
	$(CLOUD_BUILD) \
	  --config=apps/api/cloudbuild.yaml \
	  --substitutions=_REGION=$(GCP_REGION),_TAG=$(DEPLOY_TAG),_COMMIT=$(COMMIT) \
	  --project=$(GCP_PROJECT) .
	$(CLOUD_BUILD) \
	  --config=apps/web/cloudbuild.yaml \
	  --substitutions=_REGION=$(GCP_REGION),_TAG=$(DEPLOY_TAG),_DOCS_URL=$(DOCS_URL) \
	  --project=$(GCP_PROJECT) .

## Parse image changes rarely and is large enough to keep out of normal deploys.
## Run separately so normal `make push` stays fast.
push-parse:
	@echo "Building and pushing parse image with tag $(DEPLOY_TAG)..."
	$(CLOUD_BUILD) \
	  --config=apps/parse/cloudbuild.yaml \
	  --substitutions=_REGION=$(GCP_REGION),_TAG=$(DEPLOY_TAG) \
	  --project=$(GCP_PROJECT) .

push-inference:
	@echo "Building and pushing inference image with tag $(DEPLOY_TAG) (model $(INFERENCE_MODEL_REPO))..."
	$(CLOUD_BUILD) \
	  --config=apps/inference/cloudbuild.yaml \
	  --substitutions=_REGION=$(GCP_REGION),_TAG=$(DEPLOY_TAG),_MODEL_REPO=$(INFERENCE_MODEL_REPO),_ENV=$(GCP_ENV) \
	  --project=$(GCP_PROJECT) .

push-embed:
	@echo "Building and pushing embed image with tag $(DEPLOY_TAG)..."
	$(CLOUD_BUILD) \
	  --config=apps/embed/cloudbuild.yaml \
	  --substitutions=_REGION=$(GCP_REGION),_TAG=$(DEPLOY_TAG) \
	  --project=$(GCP_PROJECT) .

## First private-inference infrastructure apply expects inference:latest and
## embed:latest because Cloud Run services do not exist yet. After creation,
## use deploy-inference/deploy-embed for immutable timestamped rollouts.
push-private-inference:
	@echo "Building and pushing private inference images with tag latest (model $(INFERENCE_MODEL_REPO))..."
	$(CLOUD_BUILD) \
	  --config=apps/inference/cloudbuild.yaml \
	  --substitutions=_REGION=$(GCP_REGION),_TAG=latest,_MODEL_REPO=$(INFERENCE_MODEL_REPO),_ENV=$(GCP_ENV) \
	  --project=$(GCP_PROJECT) .
	$(CLOUD_BUILD) \
	  --config=apps/embed/cloudbuild.yaml \
	  --substitutions=_REGION=$(GCP_REGION),_TAG=latest \
	  --project=$(GCP_PROJECT) .

## Default cloud deploy. Build all deployable images from the current checkout
## and update Cloud Run to those exact immutable tags. Terraform is not part of
## app deployment; it owns infrastructure/config shape.
deploy:
	@echo "Deploying api/web/parse with tag $(DEPLOY_TAG)"
	$(CLOUD_BUILD) \
	  --config=apps/api/cloudbuild.yaml \
	  --substitutions=_REGION=$(GCP_REGION),_TAG=$(DEPLOY_TAG),_COMMIT=$(COMMIT) \
	  --project=$(GCP_PROJECT) .
	$(CLOUD_BUILD) \
	  --config=apps/web/cloudbuild.yaml \
	  --substitutions=_REGION=$(GCP_REGION),_TAG=$(DEPLOY_TAG),_DOCS_URL=$(DOCS_URL) \
	  --project=$(GCP_PROJECT) .
	$(CLOUD_BUILD) \
	  --config=apps/parse/cloudbuild.yaml \
	  --substitutions=_REGION=$(GCP_REGION),_TAG=$(DEPLOY_TAG) \
	  --project=$(GCP_PROJECT) .
	gcloud run services update api \
	  --image=$(API_IMAGE) \
	  --region=$(GCP_REGION) \
	  --project=$(GCP_PROJECT)
	gcloud run services update agents \
	  --image=$(API_IMAGE) \
	  --region=$(GCP_REGION) \
	  --project=$(GCP_PROJECT)
	gcloud run services update worker \
	  --image=$(API_IMAGE) \
	  --region=$(GCP_REGION) \
	  --project=$(GCP_PROJECT)
	gcloud run jobs update migrate \
	  --image=$(API_IMAGE) \
	  --region=$(GCP_REGION) \
	  --project=$(GCP_PROJECT)
	gcloud run services update web \
	  --image=$(WEB_IMAGE) \
	  --region=$(GCP_REGION) \
	  --project=$(GCP_PROJECT)
	gcloud run services update parse \
	  --image=$(PARSE_IMAGE) \
	  --region=$(GCP_REGION) \
	  --project=$(GCP_PROJECT)

deploy-all: deploy

deploy-api:
	@echo "Deploying api/agents/worker with tag $(DEPLOY_TAG)"
	$(CLOUD_BUILD) \
	  --config=apps/api/cloudbuild.yaml \
	  --substitutions=_REGION=$(GCP_REGION),_TAG=$(DEPLOY_TAG),_COMMIT=$(COMMIT) \
	  --project=$(GCP_PROJECT) .
	gcloud run services update api \
	  --image=$(API_IMAGE) \
	  --region=$(GCP_REGION) \
	  --project=$(GCP_PROJECT)
	gcloud run services update agents \
	  --image=$(API_IMAGE) \
	  --region=$(GCP_REGION) \
	  --project=$(GCP_PROJECT)
	gcloud run services update worker \
	  --image=$(API_IMAGE) \
	  --region=$(GCP_REGION) \
	  --project=$(GCP_PROJECT)
	gcloud run jobs update migrate \
	  --image=$(API_IMAGE) \
	  --region=$(GCP_REGION) \
	  --project=$(GCP_PROJECT)

deploy-web:
	@echo "Deploying web with tag $(DEPLOY_TAG)"
	$(CLOUD_BUILD) \
	  --config=apps/web/cloudbuild.yaml \
	  --substitutions=_REGION=$(GCP_REGION),_TAG=$(DEPLOY_TAG),_DOCS_URL=$(DOCS_URL) \
	  --project=$(GCP_PROJECT) .
	gcloud run services update web \
	  --image=$(WEB_IMAGE) \
	  --region=$(GCP_REGION) \
	  --project=$(GCP_PROJECT)

## Parse changes rarely; this target rolls only the parse Cloud Run service so
## api/web do not get unnecessary new revisions.
deploy-parse:
	@echo "Deploying parse with tag $(DEPLOY_TAG)"
	$(CLOUD_BUILD) \
	  --config=apps/parse/cloudbuild.yaml \
	  --substitutions=_REGION=$(GCP_REGION),_TAG=$(DEPLOY_TAG) \
	  --project=$(GCP_PROJECT) .
	gcloud run services update parse \
	  --image=$(PARSE_IMAGE) \
	  --region=$(GCP_REGION) \
	  --project=$(GCP_PROJECT)

deploy-inference:
	@echo "Deploying inference with tag $(DEPLOY_TAG) (model $(INFERENCE_MODEL_REPO))"
	$(CLOUD_BUILD) \
	  --config=apps/inference/cloudbuild.yaml \
	  --substitutions=_REGION=$(GCP_REGION),_TAG=$(DEPLOY_TAG),_MODEL_REPO=$(INFERENCE_MODEL_REPO),_ENV=$(GCP_ENV) \
	  --project=$(GCP_PROJECT) .
	gcloud run services update inference \
	  --image=$(INFERENCE_IMAGE) \
	  --region=$(GCP_REGION) \
	  --project=$(GCP_PROJECT)

deploy-embed:
	@echo "Deploying embed with tag $(DEPLOY_TAG)"
	$(CLOUD_BUILD) \
	  --config=apps/embed/cloudbuild.yaml \
	  --substitutions=_REGION=$(GCP_REGION),_TAG=$(DEPLOY_TAG) \
	  --project=$(GCP_PROJECT) .
	gcloud run services update embed \
	  --image=$(EMBED_IMAGE) \
	  --region=$(GCP_REGION) \
	  --project=$(GCP_PROJECT)

apply-infra:
	cd $(TF_ENV_DIR) && terraform init -input=false && terraform apply

apply-infra-auto:
	cd $(TF_ENV_DIR) && terraform init -input=false && terraform apply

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

# Who can read which files, and the job queue, on the PostgreSQL from `make up`. Uses its own
# temporary database.
integration:
	TEST_DATABASE_URL=postgresql+psycopg://tride:tride@localhost:15432/tride \
	TEST_GRAPH_URL="$(GRAPH_URL)" TEST_GRAPH_PASSWORD="$(GRAPH_PASSWORD)" uv run --group dev pytest tests/integration/ -q

# End-to-end agent eval. Drives the live API with a curated question
# set, scores answers via deterministic checks + LLM-as-judge, and
# writes results to tests/eval/results-<ts>.json for diff/trend.
# Edit tests/eval/questions.yaml to match your project corpus.
eval:
	uv run --group dev python tests/eval/run_eval.py
