# PDP Integration Guide

This guide is for two audiences:

- **Platform administrators and resource owners** who configure permissions in the PDP console
  ([Part 1](#part-1-using-the-console)).
- **Application developers** who integrate a service with the PDP so it can ask "is this user
  allowed to do X?" ([Part 2](#part-2-integrating-an-application)).

Interactive API docs (Swagger) are served by the backend at `/docs`.

---

## Concepts

| Term | Meaning |
| --- | --- |
| **User** | A person. Either a *platform user* (has an account in the PDP) or an *external user* identified only by an ID/email string sent by your application. |
| **Group** | A set of users (platform or external). Permissions granted to a group apply to all members. |
| **APP** | An application integrated with the PDP. Each APP has an **Owner**, its own **feature Actions**, and **API Keys**. |
| **APP Action** | A feature permission inside an APP (e.g. `read`, `submit`, `approve`). Granted to Groups or to everyone (`user:*`). |
| **Data hierarchy** | `Source > Resource > Document` (e.g. a database > table > partition, or bucket > folder > file). |
| **Data Action** | An operation on data. System-wide defaults are `select`, `insert`, `update`, `delete`, `manage`; Source owners can add custom ones (e.g. `export`, `mask_pii`). |
| **Data grant** | "Subject may perform Action on this node", where the subject is a user, group, APP, or everyone (`user:*`). Grants on a node are **inherited by every node below it**. |
| **Intersection (User ∩ APP)** | When an APP acts on behalf of a user, access is allowed only if **both** the user and the APP have the permission. |

Roles in the console:

- **Admin** sees and manages everything (all APPs, Sources, Groups, users, system-wide Actions).
- **Owner** (any user who owns an APP or a data Source) manages only what they own.

---

## Part 1: Using the console

### Signing in

- **Username and password**, or
- **SSO** (button shown when SSO is enabled). On a user's first SSO sign-in an account is created
  automatically. If an account with the same username already exists, it is linked instead.

To give someone access before they have ever signed in, an Admin can create the account under
**Users > Add user** with **SSO only (no password)** checked. Add them to Groups right away; the
first SSO sign-in with that username lands on this account and they can use the system
immediately.

### Typical setup flow

1. **Users**: create accounts (or let people sign in with SSO), and mark Admins.
2. **Groups**: create groups such as `data-engineers` and add members. You can add external users
   by typing their ID or email.
3. **APP Settings** (Admin creates the APP and assigns an Owner; the Owner manages the rest):
   - Define the APP's feature Actions (e.g. `read`, `write`, `submit`).
   - Bind Groups to each Action, or mark an Action as available to everyone (`user:*`).
   - Under **Data Permissions**, bind which data the APP itself may touch.
   - Under **API Keys**, generate a key for the APP's backend. The key is shown **once**.
4. **Data Permissions**:
   - Admins maintain **system-wide Actions**, which every Source always has.
   - Create the hierarchy: add a Source, then Resources and Documents under it.
   - Select a node and grant Actions to a user, Group, APP, or everyone. Grants are inherited
     downwards; the panel shows both direct and inherited grants.
5. **Permission Testing**: verify the result before going live:
   - *APP Feature Permissions*: which Actions a user has in an APP.
   - *Data Permissions (Single Object / Check)*: what a user, an APP, or User ∩ APP can do on one
     node, plus a live `POST /api/v1/pdp/data/check` call with its raw JSON.
   - *Data Permissions (Accessible List)*: everything a subject can reach.

---

## Part 2: Integrating an application

### 1. Get an API Key

Ask the APP's Owner (or an Admin) to generate one under **APP Settings > API Keys**. Store it in
your secret manager. Keys can have an expiry and can be revoked at any time.

Send it on every request, using either header:

```http
X-API-Key: pdp_app_xxxxxxxx
Authorization: Bearer pdp_app_xxxxxxxx
```

An API Key is bound to its APP:

- You never need to pass `app_id` / `app`; the key's APP is used automatically.
- Passing a different APP returns `403`.

### 2. Identify the user

Endpoints that evaluate a user accept **one** of:

| Field | Value |
| --- | --- |
| `user_id` | The PDP user's UUID |
| `user` | A platform username, **or** any external identifier (e.g. `partner@external.io`) for people without a PDP account |

External users get permissions through Groups they were added to as external members, through
direct data grants, or through `user:*` (everyone).

### 3. What responses contain

Calls made with an API Key receive **only the decision**: `{"allowed": true|false}` for checks,
or `{"allowed_actions": [...]}` for lists. They never include the user's groups or IDs, which
grants produced the decision, other APPs or users with access, owners, or nodes outside your
APP's scope.

- **Unknown users, user IDs, nodes and Actions are a plain deny** (`200` with
  `{"allowed": false}` or an empty list), not `404`. You cannot tell "does not exist" from "not
  allowed", by design.
- To understand *why* a decision came out the way it did, ask an Admin or the APP Owner to use
  **Permission Testing** in the console, which shows the full explanation.
- Every API Key call to `/api/v1/pdp/*` is written to the PDP audit log (APP, endpoint, user,
  target, Action, decision).

### 4. Check APP feature permissions

Use these to gate features in your APP's UI or API.

**Single check**

```http
POST /api/v1/pdp/check
X-API-Key: pdp_app_xxxxxxxx
Content-Type: application/json

{ "user": "alice", "action": "submit" }
```

```json
{ "allowed": true }
```

Treat anything other than `allowed: true` as deny. An Action your APP has not defined is always
denied.

**All Actions for a user** (e.g. to build a menu once per session):

```http
GET /api/v1/pdp/permissions?user=alice
```

```json
{ "allowed_actions": ["read", "submit"] }
```

### 5. Check data permissions

Every data check is evaluated in one of two modes, chosen by whether you send a user:

| You send | Allowed when |
| --- | --- |
| API Key only | your APP has the permission |
| API Key + user | the user **and** your APP both have it (User ∩ APP) |

When acting for an end user, **always send the user** so the intersection rule applies.

**Single check**

```http
POST /api/v1/pdp/data/check
X-API-Key: pdp_app_xxxxxxxx
Content-Type: application/json

{
  "target_type": "source",
  "target_id": "3782216f-83e1-4007-aa9f-6ae23a864904",
  "action": "insert",
  "user": "partner@external.io"
}
```

```json
{ "allowed": false }
```

**Other data endpoints**

| Endpoint | Response |
| --- | --- |
| `GET /api/v1/pdp/data/permissions?target_type=&target_id=[&user=]` | `{"allowed_actions": [...]}` on that node |
| `POST /api/v1/pdp/data/app-check` with `{ "target_type", "target_id", "action" }` | `{"allowed": ...}` for your APP alone |
| `GET /api/v1/pdp/data/app-permissions[?source_id=][&action=]` | Tree of the nodes your APP can access |
| `GET /api/v1/pdp/data/user-permissions?user=[&source_id=][&action=]` | Tree of the nodes the user can access through your APP (User ∩ APP) |

The two inventory endpoints return only nodes with at least one allowed Action, plus their
parents so the tree is complete:

```json
{
  "sources": [
    {
      "id": "49e38167-…",
      "name": "source2",
      "path": "source2",
      "allowed_actions": ["insert"],
      "resources": [
        {
          "id": "60d525eb-…",
          "name": "orders",
          "path": "source2 / orders",
          "allowed_actions": ["insert"],
          "documents": []
        }
      ]
    }
  ]
}
```

Node IDs come from these inventories, from `GET /api/v1/data/sources` (below), or from the
console.

### 6. Read and manage data nodes with the API Key

The APP can also use the Data API, limited by its own data permissions:

| Request | APP needs one of these Actions on the node (or an ancestor) |
| --- | --- |
| `GET /api/v1/data/sources` | any Action (only accessible nodes are returned; owner fields are `null`) |
| `GET /api/v1/data/grants?target_type=&target_id=` | `manage` (the list shows who else has access) |
| `POST /api/v1/data/sources/{id}/resources`, `POST /api/v1/data/resources/{id}/documents` | `insert`, `manage` |
| `DELETE /api/v1/data/resources/{id}`, `DELETE /api/v1/data/documents/{id}` | `delete`, `manage` |
| `POST /api/v1/data/sources/{id}/actions`, `POST /api/v1/data/grants` | `manage` |
| `DELETE /api/v1/data/sources/{id}/actions/{action_id}`, `DELETE /api/v1/data/grants/{id}` | `manage`, `delete` |
| `GET /api/v1/data/grants/by-app/{own_app_id}` | its own APP only |

Creating Sources, managing APPs, Groups and users are console-only (Admin) operations and reject
API Keys.

### 7. Errors

| Status | Meaning |
| --- | --- |
| `401` | Missing, invalid, expired or revoked API Key (`{"detail": "Invalid or revoked API Key"}`) |
| `403` | Your APP is not allowed: you named a different APP (`app` / `app_id`), or a Data API call lacks the required Action |
| `404` | Data API only: unknown node (decision endpoints answer "deny" instead) |
| `409` | Conflict (duplicate name, grant already exists) |
| `422` | Invalid request body or missing required field |

Errors always have a human-readable `detail` field.

### 8. Recommendations

- **Fail closed**: if the PDP is unreachable or returns an error, deny.
- **Check per request** for sensitive operations; for UI menus, fetch
  `/api/v1/pdp/permissions` once per session and cache it briefly (seconds to a few minutes).
- **One API Key per deployment environment**, with an expiry; rotate by generating a new key,
  deploying it, then revoking the old one.
- Grant data to the APP at the **highest level that is correct** and rely on inheritance, instead
  of granting every Document individually.

### Request flow

```mermaid
sequenceDiagram
    participant U as End user
    participant A as Your APP backend
    participant P as PDP backend
    participant S as SpiceDB
    U->>A: Export /sales/2026 as alice
    A->>P: POST /api/v1/pdp/data/check (X-API-Key, user=alice, action=export)
    P->>P: Resolve APP from key, user, node lineage
    P->>S: CheckBulkPermissions (user and APP on node and ancestors)
    S-->>P: decisions for user and APP
    P-->>A: {"allowed": user allowed AND APP allowed}
    A-->>U: 200 OK or 403 Forbidden
```
