# PDP Helm Chart

Deploys the PDP permission management console to Kubernetes:

| Component | Image | Notes |
| --- | --- | --- |
| frontend | `pdp-frontend` (nginx) | Serves the React SPA and proxies `/api` to the backend, so the browser, the API and the SSO callback share one origin |
| backend | `pdp-backend` (FastAPI) | Console and integration APIs |
| spicedb | `authzed/spicedb` | Optional (`spicedb.enabled`), uses **PostgreSQL** as its datastore |

PostgreSQL is **not** deployed by this chart. Point it at a managed or existing PostgreSQL
instance with two databases: one for the application (`permission_app`) and one for the SpiceDB
datastore (`spicedb`). See `infra/postgres/init-databases.sql` for the local equivalent.

## Build and push the images

```bash
# from the repository root
docker build -f backend/Dockerfile -t <registry>/pdp-backend:0.1.0 .
docker build -t <registry>/pdp-frontend:0.1.0 frontend
docker push <registry>/pdp-backend:0.1.0
docker push <registry>/pdp-frontend:0.1.0
```

## Secrets in Vault

Every sensitive setting is read from a single Kubernetes Secret (`secrets.name`, default
`pdp-secrets`). Store these keys in **one Vault KV entry** (e.g. `secret/pdp`) and sync it into
that Secret:

| Key | Required | Example / format | Used by |
| --- | --- | --- | --- |
| `DATABASE_URL` | yes | `postgresql+asyncpg://pdp:<password>@pg.example.com:5432/permission_app` | backend, `db-migrate` job |
| `SPICEDB_DATASTORE_CONN_URI` | when `spicedb.enabled` | `postgres://spicedb:<password>@pg.example.com:5432/spicedb?sslmode=require` | spicedb, `spicedb-migrate` job |
| `SPICEDB_PRESHARED_KEY` | yes | random string, 32+ characters | backend, spicedb, `schema-push` job |
| `JWT_SECRET_KEY` | yes | random string, 32+ bytes (signs console sessions and the SSO state cookie) | backend |
| `DEFAULT_ADMIN_USERNAME` | yes | the bootstrap admin's username | backend (first startup only) |
| `DEFAULT_ADMIN_PASSWORD` | yes | the bootstrap admin's password | backend (first startup only) |
| `OIDC_CLIENT_SECRET` | when SSO uses a confidential client | the client secret from your identity provider | backend |

Notes:

- `DATABASE_URL` must use the `postgresql+asyncpg://` scheme; `SPICEDB_DATASTORE_CONN_URI` uses
  plain `postgres://`.
- The bootstrap admin is only created when the `users` table is empty. Changing these values later
  does not change an existing account.
- Rotating `JWT_SECRET_KEY` signs everyone out. Rotating `SPICEDB_PRESHARED_KEY` needs the backend
  and SpiceDB to restart together.

Example with the Vault CLI:

```bash
vault kv put secret/pdp \
  DATABASE_URL='postgresql+asyncpg://pdp:...@pg.example.com:5432/permission_app' \
  SPICEDB_DATASTORE_CONN_URI='postgres://spicedb:...@pg.example.com:5432/spicedb?sslmode=require' \
  SPICEDB_PRESHARED_KEY="$(openssl rand -hex 32)" \
  JWT_SECRET_KEY="$(openssl rand -hex 32)" \
  DEFAULT_ADMIN_USERNAME='admin' \
  DEFAULT_ADMIN_PASSWORD='...' \
  OIDC_CLIENT_SECRET='...'
```

### Syncing from Vault

Pick one:

- **External Secrets Operator** (built in): set `externalSecret.enabled=true`, point
  `externalSecret.secretStoreRef` at your Vault `SecretStore`/`ClusterSecretStore`, and set
  `externalSecret.vaultPath` to the KV entry (e.g. `pdp`). The chart renders an `ExternalSecret`
  that creates `secrets.name` before the migration jobs run.
- **Vault Secrets Operator, Vault Agent, or anything else**: create the Secret `secrets.name`
  with the keys above yourself, and leave `externalSecret.enabled=false`.

## Install

```bash
helm upgrade --install pdp deploy/helm/pdp -n pdp --create-namespace \
  --set publicUrl=https://pdp.example.com \
  --set ingress.host=pdp.example.com \
  --set backend.image.repository=<registry>/pdp-backend \
  --set frontend.image.repository=<registry>/pdp-frontend \
  --set externalSecret.enabled=true
```

Each install/upgrade runs, as Helm hooks:

1. `spicedb-migrate`: `spicedb datastore migrate head` against PostgreSQL (pre-install/upgrade)
2. `db-migrate`: `alembic upgrade head` for the application database (pre-install/upgrade)
3. `schema-push`: writes `spicedb/schema.zed` to SpiceDB once it is running (post-install/upgrade)

On startup the backend also creates the bootstrap admin (if there are no users) and backfills
system-wide data Actions onto every Source.

## SSO

```yaml
config:
  sso:
    enabled: true
    providerName: Company SSO
    issuer: https://keycloak.example.com/realms/pdp
    clientId: pdp-console
```

Register `<publicUrl>/api/v1/auth/sso/callback` as a redirect URI with the identity provider and
put the client secret in Vault as `OIDC_CLIENT_SECRET`.

## Key values

| Value | Default | Description |
| --- | --- | --- |
| `publicUrl` | `https://pdp.example.com` | Browser-facing URL; drives the SSO redirect URI, post-login redirect and CORS |
| `backend.replicaCount` / `frontend.replicaCount` | `2` | Replicas |
| `spicedb.enabled` | `true` | Deploy SpiceDB (PostgreSQL datastore); set `false` and `spicedb.endpoint` to use an existing one |
| `spicedb.insecure` | `true` | Plaintext gRPC to SpiceDB; set `false` for a TLS endpoint |
| `secrets.name` | `pdp-secrets` | Secret holding the keys listed above |
| `externalSecret.*` | disabled | External Secrets Operator integration for Vault |
| `ingress.*` | enabled | Single host routed to the frontend (which proxies `/api`) |
| `migrations.enabled` | `true` | Run the migration and schema hooks |
