# Klara — development and deployment helpers.
#   dev / test / lint / migrate   run locally (Docker)
#   build / push / deploy / ...   run on the swarm manager
STACK     ?= klara
IMAGE     ?= ghcr.io/jccode288/klara
IMAGE_TAG ?= $(shell git rev-parse --short HEAD 2>/dev/null)
STACKFILE := deploy/docker-stack.yml
DEVFILE   := deploy/compose.dev.yml
SECRETS   := discord_token pg_password tunnel_token discord_oauth_secret session_secret lastfm_api_key acoustid_api_key

.PHONY: help dev dev-db dev-local doctor dev-secrets down migrate migrate-prod test \
        test-integration lint fmt shell logs-dev swarm-init label secrets secret build push \
        deploy rollback ps logs backup-now backups restore rm

help:
	@grep -E '^[a-z-]+:.*?## ' $(MAKEFILE_LIST) | awk -F':.*?## ' '{printf "  %-12s %s\n", $$1, $$2}'

# ---------------------------------------------------------------- development
dev-secrets: ## write secrets/*.txt from .env (run once, or after changing the token)
	python deploy/dev_secrets.py

dev: ## run postgres + migrations + klara (role all) locally
	bash deploy/dev.sh

dev-db: ## only postgres + migrations (what the integration tests need)
	bash deploy/dev.sh --db-only

dev-local: ## run on the host (venv, no image build): ROLE=bot|web|worker|all
	bash deploy/dev-local.sh --role $(or $(ROLE),all)

doctor: ## report what the host is missing for a native run
	bash deploy/dev-local.sh --doctor

down: ## stop the dev stack (volumes are kept)
	bash deploy/dev.sh --down

logs-dev: ## follow the local klara logs
	bash deploy/dev.sh --logs

migrate: ## apply every schema branch to the dev database
	docker compose -f $(DEVFILE) run --rm migrate

test: ## run the test suite inside the image (Python 3.13)
	docker build --target test -t klara-test .
	docker run --rm klara-test pytest

test-integration: ## run the tests that need Postgres (dev stack must be up)
	docker build --target test -t klara-test .
	docker run --rm --network klara-dev_default \
	  -e KLARA_TEST_DSN="host=postgres user=klara dbname=klara password=$$(cat secrets/pg_password.txt)" \
	  klara-test pytest -m integration

lint: ## ruff + mypy + import-linter (fitness functions F1/F2)
	docker build --target test -t klara-test .
	docker run --rm klara-test sh -c "ruff check klara tests && ruff format --check klara tests && mypy klara && lint-imports"

fmt: ## format the tree
	docker build --target test -t klara-test .
	docker run --rm -v "$(CURDIR)":/app klara-test ruff format klara tests

shell: ## shell inside the test image
	docker build --target test -t klara-test .
	docker run --rm -it klara-test sh

# ---------------------------------------------------------------- deployment
swarm-init: ## one-time: make this machine a single-node swarm
	docker swarm init

label: ## one-time: mark this node as the database node (Postgres, bot and backup run here)
	docker node update --label-add klara.db=true $$(docker info -f '{{.Swarm.NodeID}}')

secrets: ## one-time: create every secret (prompts for each value; input is hidden)
	@for s in $(SECRETS); do \
	  if docker secret inspect $$s >/dev/null 2>&1; then echo "exists: $$s"; continue; fi; \
	  printf "%s: " $$s; stty -echo; read v; stty echo; echo; \
	  printf '%s' "$$v" | docker secret create $$s - >/dev/null && echo "created: $$s"; \
	done

secret: ## create one secret: make secret NAME=lastfm_api_key
	@printf "%s: " $(NAME); stty -echo; read v; stty echo; echo; printf '%s' "$$v" | docker secret create $(NAME) -

build: ## build both images for IMAGE_TAG
	docker build --target app    -t $(IMAGE):$(IMAGE_TAG) .
	docker build --target worker -t $(IMAGE):$(IMAGE_TAG)-worker .

push: build ## build and push both images
	docker push $(IMAGE):$(IMAGE_TAG)
	docker push $(IMAGE):$(IMAGE_TAG)-worker

migrate-prod: ## apply migrations in the running web container (it has the secret and the network)
	docker exec $$(docker ps -q -f name=$(STACK)_web | head -1) python -m alembic upgrade heads

deploy: ## deploy/update the stack (waits until services converge)
	@test -n "$(IMAGE_TAG)" || (echo "IMAGE_TAG is empty" && exit 1)
	cd deploy && IMAGE=$(IMAGE) IMAGE_TAG=$(IMAGE_TAG) docker stack deploy -c docker-stack.yml --with-registry-auth --detach=false $(STACK)

rollback: ## roll the app services back to their previous image
	for s in bot web worker; do docker service rollback $(STACK)_$$s; done

ps: ## show where every task runs and its state
	docker stack ps $(STACK) --no-trunc --format 'table {{.Name}}\t{{.Node}}\t{{.CurrentState}}\t{{.Error}}'

logs: ## follow one service: make logs S=bot
	docker service logs -f --tail 200 $(STACK)_$(S)

backup-now: ## take a database backup immediately
	docker exec $$(docker ps -q -f name=$(STACK)_backup) /scripts/backup.sh now

backups: ## list backups
	docker exec $$(docker ps -q -f name=$(STACK)_backup) ls -lh /backups

restore: ## restore a backup: make restore FILE=klara-20261114T190000Z.dump (stops the app meanwhile)
	@test -n "$(FILE)" || (echo "usage: make restore FILE=<dump name>" && exit 1)
	docker service scale $(STACK)_bot=0 $(STACK)_web=0 $(STACK)_worker=0
	docker exec $$(docker ps -q -f name=$(STACK)_backup) bash -c 'export PGPASSWORD=$$(cat $$PGPASSWORD_FILE); pg_restore --clean --if-exists --no-owner -d klara /backups/$(FILE)'
	docker service scale $(STACK)_bot=1 $(STACK)_web=1 $(STACK)_worker=1

rm: ## remove the stack (volumes and secrets are kept)
	docker stack rm $(STACK)
