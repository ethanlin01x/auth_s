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
- On first startup, if the `users` table is empty, a bootstrap admin account is created from `DEFAULT_ADMIN_USERNAME` / `DEFAULT_ADMIN_PASSWORD`. Set both in `backend/.env` (copy `backend/.env.example`); if either is empty, no account is created.

### 4. Start the frontend (hot reload)

In another terminal:

```bash
make dev-frontend
```

- Frontend dev server: `http://localhost:5173` (`/api` is proxied to `http://localhost:8000`)

## Sign-in: Password and SSO

Password login is always available. SSO uses OpenID Connect (Authorization Code + PKCE) and works
with any compliant provider (Keycloak, Microsoft Entra ID, Okta, Google, ...). When enabled, the
login page shows a "Sign in with ..." button next to the password form.

- On an SSO user's first sign-in, a matching account is created automatically (non-admin).
- If a local account with the same username already exists, it is linked to the SSO identity and
  keeps its password, role and groups.
- The username is taken from `OIDC_USERNAME_CLAIM` (default `preferred_username`), falling back to
  `email`, then `sub`. Because of that linking rule, only point this at an identity provider you trust
  to control usernames.

Configure it in `backend/.env`:

```bash
SSO_ENABLED=true
SSO_PROVIDER_NAME=Keycloak
OIDC_ISSUER=http://localhost:8080/realms/pdp
OIDC_CLIENT_ID=pdp-console
OIDC_CLIENT_SECRET=<client secret>
OIDC_REDIRECT_URI=http://localhost:5173/api/v1/auth/sso/callback
FRONTEND_URL=http://localhost:5173
```

Register `OIDC_REDIRECT_URI` as an allowed redirect URI with your identity provider.

### Local SSO testing with Keycloak

```bash
make sso-up
```

This starts Keycloak on `http://localhost:8080` with a `pdp` realm, a `pdp-console` client, and a
test user, all defined in `infra/keycloak/pdp-realm.json` (see that file for the client secret and
test user credentials).

## Common Commands

- `make db-migrate`: run Alembic database migrations
- `make schema-push`: push `spicedb/schema.zed` to SpiceDB
- `make test`: run backend pytest
- `make lint`: run Ruff, TypeScript typecheck, and ESLint
- `make sso-up`: start the optional local Keycloak identity provider
- `make down`: stop and remove Docker containers
