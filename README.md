# Permission System

A permission system project:
- **Frontend**: React 19 + TypeScript + Vite + Tailwind CSS (`pnpm`)
- **Backend**: Python + FastAPI + SQLAlchemy (async) + Alembic + `authzed` (`uv`)
- **Database**: PostgreSQL 16 + SpiceDB (PostgreSQL datastore)

## Project Structure

```text
.
├── docker-compose.yml       # PostgreSQL + SpiceDB + SpiceDB migration
├── infra/postgres/          # PostgreSQL init scripts that create the databases (permission_app & spicedb)
├── spicedb/schema.zed       # SpiceDB ReBAC schema definition
├── backend/                 # FastAPI backend (uv)
├── frontend/                # React + TypeScript frontend (pnpm)
└── Makefile                 # Common development commands
```

## Quick Start

### 1. Start PostgreSQL and SpiceDB

```bash
make up
```

Default ports (configurable in the root `.env`):
- **PostgreSQL**: `localhost:5432` (hosts both the `permission_app` and `spicedb` databases)
- **SpiceDB gRPC**: `localhost:50051`
- **SpiceDB HTTP**: `localhost:8443`

### 2. Run database migrations and push the SpiceDB schema

```bash
make db-migrate
make schema-push
```

### 3. Start the backend (hot reload)

```bash
make dev-backend
```

- API docs (Swagger): `http://localhost:8000/docs`
- Health check: `http://localhost:8000/api/v1/health`
- On first startup, if the `users` table is empty, a default account is created automatically (configurable in `backend/.env`): `admin` / `admin123`

### 4. Start the frontend (hot reload)

In another terminal:

```bash
make dev-frontend
```

- Frontend dev server: `http://localhost:5173` (`/api` is proxied to `http://localhost:8000`)

## Common Commands

- `make db-migrate`: run Alembic database migrations
- `make schema-push`: push `spicedb/schema.zed` to SpiceDB
- `make test`: run backend pytest
- `make lint`: run Ruff, TypeScript typecheck, and ESLint
- `make down`: stop and remove Docker containers
