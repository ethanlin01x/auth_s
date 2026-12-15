.PHONY: up sso-up down logs ps schema-push db-migrate dev-backend dev-frontend test lint

up:
	docker compose up -d

sso-up:
	docker compose --profile sso up -d keycloak

down:
	docker compose --profile sso down

logs:
	docker compose logs -f

ps:
	docker compose ps

schema-push:
	cd backend && uv run python -m scripts.push_schema

db-migrate:
	cd backend && uv run alembic upgrade head

dev-backend:
	cd backend && uv run uvicorn app.main:app --reload --host 0.0.0.0 --port 8000

dev-frontend:
	cd frontend && pnpm dev

test:
	cd backend && uv run pytest

lint:
	cd backend && uv run ruff check .
	cd frontend && pnpm typecheck && pnpm lint
