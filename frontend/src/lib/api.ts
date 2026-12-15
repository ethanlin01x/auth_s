const TOKEN_STORAGE_KEY = "pdp_access_token";

export interface ServiceStatus {
  ok: boolean;
  detail: string;
}

export interface HealthResponse {
  status: "ok" | "degraded";
  postgres: ServiceStatus;
  spicedb: ServiceStatus;
}

export interface GroupSummary {
  id: string;
  name: string;
}

export interface User {
  id: string;
  username: string;
  is_admin: boolean;
  created_at: string;
  groups: GroupSummary[];
  sso_linked: boolean;
  has_password: boolean;
}

export interface AuthProviders {
  password: boolean;
  sso: boolean;
  sso_provider_name: string;
}

export const SSO_LOGIN_PATH = "/api/v1/auth/sso/login";

export interface GroupMember {
  id: string;
  username: string;
  is_external: boolean;
}

export interface GroupItem {
  id: string;
  name: string;
  created_at: string;
  members: GroupMember[];
}

export interface AppActionItem {
  id: string;
  app_id: string;
  name: string;
  is_public: boolean;
  created_at: string;
  groups: GroupSummary[];
}

export interface AppOptionItem {
  id: string;
  name: string;
  owner_id: string;
  owner_username: string;
}

export interface AppItem {
  id: string;
  name: string;
  owner_id: string;
  owner_username: string;
  created_at: string;
  actions: AppActionItem[];
}

export interface AppApiKeyItem {
  id: string;
  app_id: string;
  name: string;
  key_prefix: string;
  is_active: boolean;
  expires_at: string | null;
  last_used_at: string | null;
  created_at: string;
}

export interface AppApiKeyCreateResponse extends AppApiKeyItem {
  api_key: string;
}

export interface ActionDecision {
  id: string;
  name: string;
  allowed: boolean;
  via_public: boolean;
  granted_by_groups: GroupSummary[];
}

export interface UserAppPermissionsResponse {
  user: {
    id: string | null;
    username: string;
    is_external: boolean;
    spicedb_subject: string;
    groups: GroupSummary[];
  };
  app: {
    id: string;
    name: string;
    owner_id: string;
    owner_username: string;
  };
  is_owner: boolean;
  engine: string;
  allowed_actions: string[];
  actions: ActionDecision[];
}

export type DataTargetType = "source" | "resource" | "document";
export type DataSubjectType = "user" | "group" | "app" | "public";

export interface GlobalDataActionItem {
  id: string;
  name: string;
  created_at: string;
  applied_sources_count: number;
}

export interface DataSourceActionItem {
  id: string;
  source_id: string;
  name: string;
  is_global: boolean;
  created_at: string;
}

export interface DataDocumentItem {
  id: string;
  resource_id: string;
  name: string;
  created_at: string;
}

export interface DataResourceItem {
  id: string;
  source_id: string;
  name: string;
  created_at: string;
  documents: DataDocumentItem[];
}

export interface DataSourceItem {
  id: string;
  name: string;
  owner_id: string;
  owner_username: string;
  created_at: string;
  actions: DataSourceActionItem[];
  resources: DataResourceItem[];
}

export interface DataGrantItem {
  id: string;
  source_id: string;
  target_type: DataTargetType;
  target_id: string;
  target_name: string;
  action_id: string;
  action_name: string;
  subject_type: DataSubjectType;
  subject_id: string;
  subject_label: string;
  subject_is_external: boolean;
  created_at: string;
}

export interface DataNodeGrantsResponse {
  source_id: string;
  target_type: DataTargetType;
  target_id: string;
  direct_grants: DataGrantItem[];
  inherited_grants: DataGrantItem[];
}

export interface DataGrantSource {
  target_type: DataTargetType;
  target_id: string;
  target_name: string;
  subject_type: DataSubjectType;
  subject_label: string;
}

export interface DataActionDecision {
  id: string;
  name: string;
  allowed: boolean;
  user_allowed?: boolean | null;
  app_allowed?: boolean | null;
  sources: DataGrantSource[];
  app_sources?: DataGrantSource[];
}

export type EvaluationMode = "user_only" | "app_only" | "intersection";

export interface UserDataPermissionsResponse {
  mode: EvaluationMode;
  user: {
    id: string | null;
    username: string;
    is_external: boolean;
    spicedb_subject: string;
    groups: GroupSummary[];
  } | null;
  app: {
    id: string;
    name: string;
    owner_id: string;
    owner_username: string;
  } | null;
  intersection_mode: boolean;
  target: {
    target_type: DataTargetType;
    target_id: string;
    source_id: string;
    source_name: string;
    resource_id: string | null;
    resource_name: string | null;
    document_id: string | null;
    document_name: string | null;
    path: string;
  };
  engine: string;
  allowed_actions: string[];
  actions: DataActionDecision[];
}

export interface DataPermissionCheckResponse {
  mode: EvaluationMode;
  user_id: string | null;
  user: string | null;
  is_external: boolean;
  app_id: string | null;
  app_name: string | null;
  intersection_mode: boolean;
  target_type: DataTargetType;
  target_id: string;
  path: string;
  action: string;
  action_exists: boolean;
  allowed: boolean;
  user_allowed: boolean | null;
  app_allowed: boolean | null;
  engine: string;
  sources: DataGrantSource[];
  app_sources: DataGrantSource[];
}

export interface UserDataDocumentPermissions {
  id: string;
  name: string;
  path: string;
  allowed_actions: string[];
  actions: DataActionDecision[];
}

export interface UserDataResourcePermissions {
  id: string;
  name: string;
  path: string;
  allowed_actions: string[];
  actions: DataActionDecision[];
  documents: UserDataDocumentPermissions[];
}

export interface UserDataSourcePermissions {
  id: string;
  name: string;
  path: string;
  allowed_actions: string[];
  actions: DataActionDecision[];
  resources: UserDataResourcePermissions[];
}

export interface UserDataInventoryResponse {
  mode: EvaluationMode;
  user: {
    id: string | null;
    username: string;
    is_external: boolean;
    spicedb_subject: string;
    groups: GroupSummary[];
  } | null;
  app: {
    id: string;
    name: string;
    owner_id: string;
    owner_username: string;
  } | null;
  intersection_mode: boolean;
  engine: string;
  summary: {
    total_sources: number;
    total_resources: number;
    total_documents: number;
    accessible_sources: number;
    accessible_resources: number;
    accessible_documents: number;
  };
  sources: UserDataSourcePermissions[];
}

export interface AppDataInventoryResponse {
  app: {
    id: string;
    name: string;
    owner_id: string;
    owner_username: string;
  };
  spicedb_subject: string;
  engine: string;
  summary: {
    total_sources: number;
    total_resources: number;
    total_documents: number;
    accessible_sources: number;
    accessible_resources: number;
    accessible_documents: number;
  };
  sources: UserDataSourcePermissions[];
}

export interface LoginResponse {
  access_token: string;
  token_type: string;
  user: User;
}

export class ApiError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

export function getStoredToken(): string | null {
  return window.localStorage.getItem(TOKEN_STORAGE_KEY);
}

export function setStoredToken(token: string): void {
  window.localStorage.setItem(TOKEN_STORAGE_KEY, token);
}

export function clearStoredToken(): void {
  window.localStorage.removeItem(TOKEN_STORAGE_KEY);
}

/**
 * Pick up the result of an SSO round trip from the URL fragment (#sso_token / #sso_error),
 * store the token, and strip the fragment from the address bar. Returns the SSO error, if any.
 */
export function consumeSsoRedirect(): string | null {
  const params = new URLSearchParams(window.location.hash.replace(/^#/, ""));
  const token = params.get("sso_token");
  const error = params.get("sso_error");
  if (!token && !error) {
    return null;
  }
  if (token) {
    setStoredToken(token);
  }
  window.history.replaceState(null, "", window.location.pathname + window.location.search);
  return error;
}

async function requestJson<T>(
  path: string,
  options: RequestInit = {},
  token?: string | null,
): Promise<T> {
  const headers = new Headers(options.headers);
  if (options.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  if (token) {
    headers.set("Authorization", `Bearer ${token}`);
  }

  const response = await fetch(path, { ...options, headers });

  if (!response.ok) {
    let message = `HTTP ${response.status}: ${response.statusText}`;
    try {
      const data = (await response.json()) as { detail?: string | Array<{ msg?: string }> };
      if (typeof data.detail === "string") {
        message = data.detail;
      } else if (Array.isArray(data.detail) && data.detail.length > 0 && data.detail[0].msg) {
        message = data.detail[0].msg;
      }
    } catch {
      // Keep default HTTP error message
    }
    throw new ApiError(response.status, message);
  }

  if (response.status === 204) {
    return undefined as T;
  }

  return (await response.json()) as T;
}

export function fetchHealth(): Promise<HealthResponse> {
  return requestJson<HealthResponse>("/api/v1/health");
}

export function login(username: string, password: string): Promise<LoginResponse> {
  return requestJson<LoginResponse>("/api/v1/auth/login", {
    method: "POST",
    body: JSON.stringify({ username, password }),
  });
}

export function fetchAuthProviders(): Promise<AuthProviders> {
  return requestJson<AuthProviders>("/api/v1/auth/providers");
}

export function fetchCurrentUser(token: string): Promise<User> {
  return requestJson<User>("/api/v1/auth/me", { method: "GET" }, token);
}

export function listUsers(token: string, query?: string): Promise<User[]> {
  const trimmed = query?.trim();
  const path = trimmed ? `/api/v1/users?q=${encodeURIComponent(trimmed)}` : "/api/v1/users";
  return requestJson<User[]>(path, { method: "GET" }, token);
}

/** Pass `password: null` to create an SSO-only account claimed on the user's first SSO sign-in. */
export function createUser(
  token: string,
  username: string,
  password: string | null,
  isAdmin = false,
): Promise<User> {
  return requestJson<User>(
    "/api/v1/users",
    {
      method: "POST",
      body: JSON.stringify({ username, password, is_admin: isAdmin }),
    },
    token,
  );
}

export function updateUserAdmin(token: string, userId: string, isAdmin: boolean): Promise<User> {
  return requestJson<User>(
    `/api/v1/users/${userId}`,
    {
      method: "PATCH",
      body: JSON.stringify({ is_admin: isAdmin }),
    },
    token,
  );
}

export function deleteUser(token: string, userId: string): Promise<void> {
  return requestJson<void>(`/api/v1/users/${userId}`, { method: "DELETE" }, token);
}

export function listAppOptions(token: string): Promise<AppOptionItem[]> {
  return requestJson<AppOptionItem[]>("/api/v1/apps/options", { method: "GET" }, token);
}

export function listApps(token: string): Promise<AppItem[]> {
  return requestJson<AppItem[]>("/api/v1/apps", { method: "GET" }, token);
}

export function createApp(token: string, name: string, ownerId: string): Promise<AppItem> {
  return requestJson<AppItem>(
    "/api/v1/apps",
    {
      method: "POST",
      body: JSON.stringify({ name, owner_id: ownerId }),
    },
    token,
  );
}

export function updateAppOwner(token: string, appId: string, ownerId: string): Promise<AppItem> {
  return requestJson<AppItem>(
    `/api/v1/apps/${appId}`,
    {
      method: "PATCH",
      body: JSON.stringify({ owner_id: ownerId }),
    },
    token,
  );
}

export function deleteApp(token: string, appId: string): Promise<void> {
  return requestJson<void>(`/api/v1/apps/${appId}`, { method: "DELETE" }, token);
}

export function createAppAction(
  token: string,
  appId: string,
  name: string,
  isPublic = false,
): Promise<AppActionItem> {
  return requestJson<AppActionItem>(
    `/api/v1/apps/${appId}/actions`,
    {
      method: "POST",
      body: JSON.stringify({ name, is_public: isPublic }),
    },
    token,
  );
}

export function updateAppAction(
  token: string,
  appId: string,
  actionId: string,
  isPublic: boolean,
): Promise<AppActionItem> {
  return requestJson<AppActionItem>(
    `/api/v1/apps/${appId}/actions/${actionId}`,
    {
      method: "PATCH",
      body: JSON.stringify({ is_public: isPublic }),
    },
    token,
  );
}

export function deleteAppAction(token: string, appId: string, actionId: string): Promise<void> {
  return requestJson<void>(
    `/api/v1/apps/${appId}/actions/${actionId}`,
    { method: "DELETE" },
    token,
  );
}

export function bindGroupToAction(
  token: string,
  appId: string,
  actionId: string,
  groupId: string,
): Promise<AppActionItem> {
  return requestJson<AppActionItem>(
    `/api/v1/apps/${appId}/actions/${actionId}/groups`,
    {
      method: "POST",
      body: JSON.stringify({ group_id: groupId }),
    },
    token,
  );
}

export function unbindGroupFromAction(
  token: string,
  appId: string,
  actionId: string,
  groupId: string,
): Promise<void> {
  return requestJson<void>(
    `/api/v1/apps/${appId}/actions/${actionId}/groups/${groupId}`,
    { method: "DELETE" },
    token,
  );
}

export function listAppApiKeys(token: string, appId: string): Promise<AppApiKeyItem[]> {
  return requestJson<AppApiKeyItem[]>(`/api/v1/apps/${appId}/api-keys`, { method: "GET" }, token);
}

export function createAppApiKey(
  token: string,
  appId: string,
  name: string,
  expiresInDays?: number | null,
): Promise<AppApiKeyCreateResponse> {
  return requestJson<AppApiKeyCreateResponse>(
    `/api/v1/apps/${appId}/api-keys`,
    {
      method: "POST",
      body: JSON.stringify({
        name,
        ...(expiresInDays ? { expires_in_days: expiresInDays } : {}),
      }),
    },
    token,
  );
}

export function revokeAppApiKey(token: string, appId: string, keyId: string): Promise<void> {
  return requestJson<void>(`/api/v1/apps/${appId}/api-keys/${keyId}`, { method: "DELETE" }, token);
}

export function fetchUserAppPermissions(
  token: string,
  userQuery: string,
  appId: string,
): Promise<UserAppPermissionsResponse> {
  const params = new URLSearchParams({ user: userQuery, app_id: appId });
  return requestJson<UserAppPermissionsResponse>(
    `/api/v1/pdp/permissions?${params.toString()}`,
    { method: "GET" },
    token,
  );
}

export function listGlobalDataActions(token: string): Promise<GlobalDataActionItem[]> {
  return requestJson<GlobalDataActionItem[]>(
    "/api/v1/data/global-actions",
    { method: "GET" },
    token,
  );
}

export function createGlobalDataAction(token: string, name: string): Promise<GlobalDataActionItem> {
  return requestJson<GlobalDataActionItem>(
    "/api/v1/data/global-actions",
    {
      method: "POST",
      body: JSON.stringify({ name }),
    },
    token,
  );
}

export function deleteGlobalDataAction(token: string, actionId: string): Promise<void> {
  return requestJson<void>(`/api/v1/data/global-actions/${actionId}`, { method: "DELETE" }, token);
}

export function listDataSources(token: string): Promise<DataSourceItem[]> {
  return requestJson<DataSourceItem[]>("/api/v1/data/sources", { method: "GET" }, token);
}

export function createDataSource(
  token: string,
  name: string,
  ownerId?: string,
): Promise<DataSourceItem> {
  return requestJson<DataSourceItem>(
    "/api/v1/data/sources",
    {
      method: "POST",
      body: JSON.stringify(ownerId ? { name, owner_id: ownerId } : { name }),
    },
    token,
  );
}

export function updateDataSourceOwner(
  token: string,
  sourceId: string,
  ownerId: string,
): Promise<DataSourceItem> {
  return requestJson<DataSourceItem>(
    `/api/v1/data/sources/${sourceId}`,
    {
      method: "PATCH",
      body: JSON.stringify({ owner_id: ownerId }),
    },
    token,
  );
}

export function deleteDataSource(token: string, sourceId: string): Promise<void> {
  return requestJson<void>(`/api/v1/data/sources/${sourceId}`, { method: "DELETE" }, token);
}

export function createDataSourceAction(
  token: string,
  sourceId: string,
  name: string,
): Promise<DataSourceActionItem> {
  return requestJson<DataSourceActionItem>(
    `/api/v1/data/sources/${sourceId}/actions`,
    {
      method: "POST",
      body: JSON.stringify({ name }),
    },
    token,
  );
}

export function deleteDataSourceAction(
  token: string,
  sourceId: string,
  actionId: string,
): Promise<void> {
  return requestJson<void>(
    `/api/v1/data/sources/${sourceId}/actions/${actionId}`,
    { method: "DELETE" },
    token,
  );
}

export function createDataResource(
  token: string,
  sourceId: string,
  name: string,
): Promise<DataResourceItem> {
  return requestJson<DataResourceItem>(
    `/api/v1/data/sources/${sourceId}/resources`,
    {
      method: "POST",
      body: JSON.stringify({ name }),
    },
    token,
  );
}

export function deleteDataResource(token: string, resourceId: string): Promise<void> {
  return requestJson<void>(`/api/v1/data/resources/${resourceId}`, { method: "DELETE" }, token);
}

export function createDataDocument(
  token: string,
  resourceId: string,
  name: string,
): Promise<DataDocumentItem> {
  return requestJson<DataDocumentItem>(
    `/api/v1/data/resources/${resourceId}/documents`,
    {
      method: "POST",
      body: JSON.stringify({ name }),
    },
    token,
  );
}

export function deleteDataDocument(token: string, documentId: string): Promise<void> {
  return requestJson<void>(`/api/v1/data/documents/${documentId}`, { method: "DELETE" }, token);
}

export function listDataGrants(
  token: string,
  targetType: DataTargetType,
  targetId: string,
): Promise<DataNodeGrantsResponse> {
  const params = new URLSearchParams({ target_type: targetType, target_id: targetId });
  return requestJson<DataNodeGrantsResponse>(
    `/api/v1/data/grants?${params.toString()}`,
    { method: "GET" },
    token,
  );
}

export function createDataGrant(
  token: string,
  payload: {
    target_type: DataTargetType;
    target_id: string;
    action_id: string;
    subject_type: DataSubjectType;
    subject_id?: string;
  },
): Promise<DataGrantItem> {
  return requestJson<DataGrantItem>(
    "/api/v1/data/grants",
    {
      method: "POST",
      body: JSON.stringify(payload),
    },
    token,
  );
}

export function deleteDataGrant(token: string, grantId: string): Promise<void> {
  return requestJson<void>(`/api/v1/data/grants/${grantId}`, { method: "DELETE" }, token);
}

export function listAppDataGrants(token: string, appId: string): Promise<DataGrantItem[]> {
  return requestJson<DataGrantItem[]>(
    `/api/v1/data/grants/by-app/${appId}`,
    { method: "GET" },
    token,
  );
}

export function fetchUserDataPermissions(
  token: string,
  userQuery: string | undefined,
  targetType: DataTargetType,
  targetId: string,
  appId?: string,
): Promise<UserDataPermissionsResponse> {
  const params = new URLSearchParams({
    target_type: targetType,
    target_id: targetId,
  });
  if (userQuery?.trim()) {
    params.set("user", userQuery.trim());
  }
  if (appId) {
    params.set("app_id", appId);
  }
  return requestJson<UserDataPermissionsResponse>(
    `/api/v1/pdp/data/permissions?${params.toString()}`,
    { method: "GET" },
    token,
  );
}

export function checkDataPermission(
  token: string,
  payload: {
    user?: string;
    app_id?: string;
    target_type: DataTargetType;
    target_id: string;
    action: string;
  },
): Promise<DataPermissionCheckResponse> {
  return requestJson<DataPermissionCheckResponse>(
    "/api/v1/pdp/data/check",
    {
      method: "POST",
      body: JSON.stringify(payload),
    },
    token,
  );
}

export function fetchUserDataInventory(
  token: string,
  userQuery: string | undefined,
  options?: { appId?: string; sourceId?: string; action?: string },
): Promise<UserDataInventoryResponse> {
  const params = new URLSearchParams();
  if (userQuery?.trim()) {
    params.set("user", userQuery.trim());
  }
  if (options?.appId) {
    params.set("app_id", options.appId);
  }
  if (options?.sourceId) {
    params.set("source_id", options.sourceId);
  }
  if (options?.action?.trim()) {
    params.set("action", options.action.trim());
  }
  return requestJson<UserDataInventoryResponse>(
    `/api/v1/pdp/data/user-permissions?${params.toString()}`,
    { method: "GET" },
    token,
  );
}

export function fetchAppDataInventory(
  token: string,
  appId: string,
  options?: { sourceId?: string; action?: string },
): Promise<AppDataInventoryResponse> {
  const params = new URLSearchParams({ app_id: appId });
  if (options?.sourceId) {
    params.set("source_id", options.sourceId);
  }
  if (options?.action?.trim()) {
    params.set("action", options.action.trim());
  }
  return requestJson<AppDataInventoryResponse>(
    `/api/v1/pdp/data/app-permissions?${params.toString()}`,
    { method: "GET" },
    token,
  );
}

export function listGroups(token: string): Promise<GroupItem[]> {
  return requestJson<GroupItem[]>("/api/v1/groups", { method: "GET" }, token);
}

export function createGroup(token: string, name: string): Promise<GroupItem> {
  return requestJson<GroupItem>(
    "/api/v1/groups",
    {
      method: "POST",
      body: JSON.stringify({ name }),
    },
    token,
  );
}

export function deleteGroup(token: string, groupId: string): Promise<void> {
  return requestJson<void>(`/api/v1/groups/${groupId}`, { method: "DELETE" }, token);
}

export function addGroupMember(
  token: string,
  groupId: string,
  userIdentifier: string,
): Promise<GroupItem> {
  return requestJson<GroupItem>(
    `/api/v1/groups/${groupId}/members`,
    {
      method: "POST",
      body: JSON.stringify({ user: userIdentifier }),
    },
    token,
  );
}

export function removeGroupMember(
  token: string,
  groupId: string,
  userIdentifier: string,
): Promise<void> {
  const params = new URLSearchParams({ user: userIdentifier });
  return requestJson<void>(
    `/api/v1/groups/${groupId}/members?${params.toString()}`,
    { method: "DELETE" },
    token,
  );
}
