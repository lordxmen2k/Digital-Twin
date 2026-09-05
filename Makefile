# Digital Twin — Makefile for common dev tasks
#
# Usage:  make <target>
#
# Most targets assume you've already run `bash scripts/start_dev.sh` once
# (or at least have Postgres + the venv set up).

.PHONY: help install test test-smoke test-unit migrate-up migrate-down \
        migrate-stamp migrate-history migrate-revision reset clean lint \
        run-backend run-frontend status version

help:  ## Show this help message
	@echo "Digital Twin — available make targets:"
	@echo ""
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | sort | \
		awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-20s\033[0m %s\n", $$1, $$2}'
	@echo ""

install:  ## Set up Python venv + install backend deps + run migrations
	bash scripts/setup_dev.sh

run:  ## Start the full dev stack (backend + frontend + Docker containers)
	bash scripts/start_dev.sh

test:  ## Run all tests (smoke + unit)
	cd backend && python -m pytest -v

test-smoke:  ## Run only the end-to-end smoke tests
	cd backend && python -m pytest tests/test_smoke.py -v

test-unit:  ## Run only the unit tests
	cd backend && python -m pytest tests/test_config.py -v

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
