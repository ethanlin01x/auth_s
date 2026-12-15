# Permission System (Data Platform PDP)

A centralized **Policy Decision Point (PDP)** for a data platform. Administrators and resource
owners manage who may use which application features and which data, in one console; integrated
applications ask the PDP for decisions over a simple REST API.

- **Integration guide** (console usage and API for application developers):
  [docs/integration-guide.md](docs/integration-guide.md)
- **Kubernetes deployment** (Helm chart, Vault secrets):
  [deploy/helm/pdp/README.md](deploy/helm/pdp/README.md)

## System Overview

The PDP answers two kinds of questions:

1. **APP feature permissions**: "Can user *alice* use the `submit` feature of APP *analytics-bi*?"
   Each APP defines its own feature Actions and binds them to Groups (or to everyone).
2. **Data permissions**: "Can *alice*, through APP *analytics-bi*, `export` the table
   `warehouse / orders`?" Data is modelled as `Source > Resource > Document`. Grants on a node are
   inherited by everything below it. When an APP acts for a user, access requires **both** the user
   and the APP to be allowed (User ∩ APP).

Main capabilities:

- Users (local accounts or SSO), Admin role, and resource Owners who manage only what they own
- Groups with platform users and external (unregistered) users
- APPs with feature Actions, Group bindings, public (`user:*`) Actions, data grants and API Keys
- System-wide data Actions shared by every Source, plus per-Source custom Actions
- Permission testing tools in the console (single checks, accessible-asset inventories)
- Sign-in with username/password and/or OpenID Connect SSO (accounts created on first SSO sign-in)
- Integrated APPs (API Keys) receive only allow/deny decisions scoped to their own data; full
  explanations stay in the console, and every API Key decision call is audit-logged

All authorization decisions are evaluated by **SpiceDB** (relationship-based access control). The
application database stores the catalog (users, groups, APPs, data hierarchy, grants) and mirrors
every grant into SpiceDB relationships.

## Architecture

```mermaid
flowchart LR
    subgraph clients["Clients"]
        browser["Admin / Owner<br/>browser"]
        app["Integrated APP<br/>backend"]
    end

    idp["OIDC identity provider<br/>(Keycloak, Entra ID, Okta, ...)"]

    subgraph pdp["PDP"]
        fe["Frontend<br/>React SPA on nginx"]
        be["Backend API<br/>FastAPI"]
        spicedb["SpiceDB<br/>ReBAC engine"]
    end

    subgraph pg["PostgreSQL"]
        appdb[("permission_app<br/>catalog: users, groups,<br/>APPs, data, grants")]
        sdb[("spicedb<br/>relationships")]
    end

    vault["Vault<br/>secrets"]

    browser -- "HTTPS" --> fe
    fe -- "/api proxy" --> be
    browser -. "SSO redirect" .-> idp
    be -- "code exchange, JWKS" --> idp
    app -- "X-API-Key<br/>/api/v1/pdp, /api/v1/data" --> be
    be -- "SQLAlchemy" --> appdb
    be -- "gRPC + preshared key<br/>checks, lookups, writes" --> spicedb
    spicedb --> sdb
    vault -. "DB URLs, keys,<br/>client secret" .-> be
    vault -. "datastore URI,<br/>preshared key" .-> spicedb
```

| Component | Responsibility |
| --- | --- |
| **Frontend** | Admin console. In production, nginx serves the SPA and proxies `/api` to the backend, so the console, the API and the SSO callback share one origin. |
| **Backend** | Console APIs (session JWT), integration APIs (APP API Keys), SSO, catalog persistence, and translation of grants into SpiceDB relationships. |
| **SpiceDB** | Evaluates every permission decision from the schema in `spicedb/schema.zed`, including Group membership, `user:*`, and Source > Resource > Document inheritance. |
| **PostgreSQL** | Two databases: `permission_app` (application catalog, Alembic migrations) and `spicedb` (SpiceDB datastore). |
| **Identity provider** | Optional OIDC SSO (Authorization Code + PKCE). |
| **Vault** | Holds all secrets in production; synced into a Kubernetes Secret (see the Helm chart README). |

### Authorization model (SpiceDB)

| Definition | Relations | Meaning |
| --- | --- | --- |
| `group` | `member: user` | Group membership |
| `app` | `owner: user` | APP ownership |
| `app_action` | `app`, `grantee: user \| user:* \| group#member` | A feature Action of an APP |
| `data_permission` | `parent`, `grantee: user \| user:* \| group#member \| app` | One Action on one data node; `allowed = grantee + parent->allowed` gives top-down inheritance |

## Project Structure

```text
.
├── backend/                 # FastAPI backend (uv)
├── frontend/                # React + TypeScript frontend (pnpm), nginx image for production
├── spicedb/schema.zed       # SpiceDB ReBAC schema definition
├── deploy/helm/pdp/         # Helm chart for Kubernetes
├── docs/                    # Integration guide
├── infra/postgres/          # PostgreSQL init scripts that create the databases (permission_app & spicedb)
├── infra/keycloak/          # Local Keycloak realm for testing SSO
├── docker-compose.yml       # Local PostgreSQL + SpiceDB (+ optional Keycloak)
└── Makefile                 # Common development commands
```

Tech stack:

- **Frontend**: React 19 + TypeScript + Vite + Tailwind CSS (`pnpm`)
- **Backend**: Python + FastAPI + SQLAlchemy (async) + Alembic + `authzed` (`uv`)
- **Database**: PostgreSQL 16 + SpiceDB (PostgreSQL datastore)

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
