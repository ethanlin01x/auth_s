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
  created_at: string;
  groups: GroupSummary[];
}

export interface GroupMember {
  id: string;
  username: string;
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

export interface AppItem {
  id: string;
  name: string;
  owner_id: string;
  owner_username: string;
  created_at: string;
  actions: AppActionItem[];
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

export function fetchCurrentUser(token: string): Promise<User> {
  return requestJson<User>("/api/v1/auth/me", { method: "GET" }, token);
}

export function listUsers(token: string, query?: string): Promise<User[]> {
  const trimmed = query?.trim();
  const path = trimmed ? `/api/v1/users?q=${encodeURIComponent(trimmed)}` : "/api/v1/users";
  return requestJson<User[]>(path, { method: "GET" }, token);
}

export function createUser(token: string, username: string, password: string): Promise<User> {
  return requestJson<User>(
    "/api/v1/users",
    {
      method: "POST",
      body: JSON.stringify({ username, password }),
    },
    token,
  );
}

export function deleteUser(token: string, userId: string): Promise<void> {
  return requestJson<void>(`/api/v1/users/${userId}`, { method: "DELETE" }, token);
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
  return requestJson<void>(`/api/v1/apps/${appId}/actions/${actionId}`, { method: "DELETE" }, token);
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
  userId: string,
): Promise<GroupItem> {
  return requestJson<GroupItem>(
    `/api/v1/groups/${groupId}/members`,
    {
      method: "POST",
      body: JSON.stringify({ user_id: userId }),
    },
    token,
  );
}

export function removeGroupMember(
  token: string,
  groupId: string,
  userId: string,
): Promise<void> {
  return requestJson<void>(
    `/api/v1/groups/${groupId}/members/${userId}`,
    { method: "DELETE" },
    token,
  );
}
