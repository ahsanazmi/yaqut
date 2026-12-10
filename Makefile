.PHONY: up down infra api worker web test migrate migration lint types

infra:        ## start postgres, redis, mailpit, seaweedfs
	docker compose up -d postgres redis mailpit seaweedfs
up:           ## start everything in docker (backend + worker too)
	docker compose --profile app up -d --build
down:
	docker compose --profile app down
api:          ## run the API on the host with reload
	cd backend && .venv/bin/alembic upgrade head && .venv/bin/uvicorn app.main:app --reload --port 8000
worker:       ## run the Celery worker + beat on the host
	cd backend && .venv/bin/celery -A app.workers.celery_app worker -B -l info --concurrency 2
web:          ## run Next.js dev server
	cd frontend && npm run dev
migrate:
	cd backend && .venv/bin/alembic upgrade head
migration:    ## make migration m="message"
	cd backend && .venv/bin/alembic revision --autogenerate -m "$(m)"
test:
	cd backend && .venv/bin/pytest -q
lint:
	cd backend && .venv/bin/ruff check app tests
	cd frontend && npm run lint
types:        ## regenerate TS types from the running API's OpenAPI schema
	cd frontend && npx openapi-typescript http://localhost:8000/api/v1/openapi.json -o src/lib/api/schema.d.ts
