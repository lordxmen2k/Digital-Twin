# Digital Twin — Makefile for common dev tasks
#
# Usage:  make <target>
#
# Most targets assume you've already run `bash scripts/start_dev.sh` once
# (or at least have Postgres + the venv set up).

.PHONY: help install test test-smoke test-unit test-e2e test-v3 \
        migrate-up migrate-down \
        migrate-stamp migrate-history migrate-revision reset clean lint \
        run-backend run-frontend status version \
        docker-up docker-down docker-logs docker-build docker-ps docker-clean

help:  ## Show this help message
	@echo "Digital Twin — available make targets:"
	@echo ""
	@grep -E '^[a-zA-Z0-9_-]+:.*## .*$$' $(MAKEFILE_LIST) | sort | \
		awk 'BEGIN {FS = ":.*## "}; {printf "  \033[36m%-20s\033[0m %s\n", $$1, $$2}'
	@echo ""

install:  ## Set up Python venv + install backend deps + run migrations
	bash scripts/setup_dev.sh

typecheck:  ## Check frontend TS types + relative imports (catches broken api calls, wrong imports, sync handlers in async props)
	bash scripts/check_frontend_types.sh

run:  ## Start the full dev stack (backend + frontend + Docker containers)
	bash scripts/start_dev.sh

test:  ## Run all unit + smoke tests (via pure-Python runners; no pytest)
	cd backend && bash tests/run_all.sh

test-smoke:  ## Run only the end-to-end smoke tests
	cd backend && python3 tests/run_e2e_smoke.py

test-unit:  ## Run only the unit tests (per-test runner)
	cd backend && bash tests/run_all.sh unit

test-v3:  ## Run only the v3.x unit tests
	cd backend && for t in run_look_tests run_video_tests run_exporter_tests \
	  run_persona_modes_tests run_journal_tests run_memory_attachments_tests \
	  run_mcp_tests run_compliance_tests run_voice_style_mirror_tests \
	  run_pings_tests; do \
	    python3 tests/$$t.py; \
	  done

test-e2e:  ## Run the end-to-end smoke against a live server
	E2E_BASE_URL=http://localhost:8000 python3 backend/tests/run_e2e_smoke.py

migrate-up:  ## Apply all pending DB migrations
	cd backend && python -m app.db.migrate upgrade

migrate-down:  ## Roll back the last migration
	cd backend && python -m app.db.migrate downgrade

migrate-stamp:  ## Mark DB as up-to-date without running SQL (for existing v0.5.x DBs)
	cd backend && python -m app.db.migrate stamp

migrate-history:  ## Show all migration revisions
	cd backend && python -m app.db.migrate history

migrate-revision:  ## Create a new migration (autogenerate from model diff). Usage: make migrate-revision MSG="add X"
	cd backend && python -m app.db.migrate revision "$(MSG)" --autogenerate

reset:  ## Wipe all user data (keeps schema, drops users/twins/memories/etc.)
	bash scripts/start_dev.sh --reset

stop:  ## Stop the dev stack (preserves data volumes)
	bash scripts/stop_dev.sh

wipe:  ## ⚠️  Stop stack AND wipe ALL data volumes (fresh slate)
	bash scripts/wipe_dev.sh

clean:  ## Remove venv, node_modules, .next, build artifacts
	rm -rf backend/.venv frontend/node_modules frontend/.next
	rm -rf backend/.cache
	find . -name __pycache__ -type d -exec rm -rf {} + 2>/dev/null || true

lint:  ## Run ruff linter on backend
	cd backend && ruff check app/ migrations/ tests/

run-backend:  ## Start just the backend (assumes DB is running)
	cd backend && source .venv/Scripts/activate 2>/dev/null || source .venv/bin/activate
	cd backend && uvicorn app.main:app --reload --host 0.0.0.0 --port 8000

run-frontend:  ## Start just the frontend (assumes backend is running)
	cd frontend && npm run dev

status:  ## Check health of all services (assumes backend is running on :8000)
	curl -s http://localhost:8000/api/services/status | python -m json.tool

version:  ## Show current version
	@cat VERSION

# ── Docker ──────────────────────────────────────────────────────────────────
# One-command bring-up of the full stack: Postgres + Redis + Ollama +
# SearXNG + backend + frontend. Replaces `bash scripts/start_dev.sh`
# for folks who prefer containers. Requires Docker 20.10+ with Compose v2.

docker-build:  ## Build all Docker images (backend + frontend)
	docker compose build

docker-up:  ## Start the full stack in the background. First run pulls Ollama models (~5GB).
	docker compose up -d
	@echo ""
	@echo "Stack starting. Health-check with: make docker-ps"
	@echo "Tail logs with: make docker-logs"

docker-down:  ## Stop the stack (preserves data volumes)
	docker compose down

docker-logs:  ## Tail logs from all services (Ctrl+C to exit)
	docker compose logs -f --tail=200

docker-ps:  ## Show running services + their health status
	docker compose ps

docker-restart:  ## Restart just the backend (after env var changes, etc.)
	docker compose restart backend

docker-clean:  ## ⚠️  Stop stack AND wipe data volumes (fresh slate — all user data lost)
	docker compose down -v

docker-shell-backend:  ## Open a shell inside the backend container (for debugging)
	docker compose exec backend /bin/bash

docker-rebuild-backend:  ## Force-rebuild the backend image (after requirements.txt changes)
	docker compose build --no-cache backend
