import { type FormEvent, useCallback, useEffect, useState } from "react";
import {
  addGroupMember,
  ApiError,
  createUser,
  deleteUser,
  listGroups,
  listUsers,
  removeGroupMember,
  updateUserAdmin,
  type GroupItem,
  type User,
} from "@/lib/api";

interface UserManagementProps {
  token: string;
  currentUser: User;
  onUnauthorized: () => void;
}

function formatDateTime(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) {
    return iso;
  }
  return date.toLocaleString("en-US", {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function UserManagement({ token, currentUser, onUnauthorized }: UserManagementProps) {
  const [users, setUsers] = useState<User[]>([]);
  const [groups, setGroups] = useState<GroupItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [listError, setListError] = useState<string | null>(null);

  const [newUsername, setNewUsername] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [newIsAdmin, setNewIsAdmin] = useState(false);
  const [newSsoOnly, setNewSsoOnly] = useState(false);
  const [creating, setCreating] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [togglingAdminId, setTogglingAdminId] = useState<string | null>(null);
  const [updatingGroupKey, setUpdatingGroupKey] = useState<string | null>(null);

  const loadData = useCallback(async () => {
    setLoading(true);
    setListError(null);
    try {
      const [usersData, groupsData] = await Promise.all([listUsers(token), listGroups(token)]);
      setUsers(usersData);
      setGroups(groupsData);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        onUnauthorized();
        return;
      }
      setListError(err instanceof Error ? err.message : "Failed to load users");
    } finally {
      setLoading(false);
    }
  }, [token, onUnauthorized]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  const handleCreateUser = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setFormError(null);
    setNotice(null);
    setCreating(true);

    try {
      const created = await createUser(
        token,
        newUsername.trim(),
        newSsoOnly ? null : newPassword,
        newIsAdmin,
      );
      setUsers((prev) => [...prev, created]);
      setNewUsername("");
      setNewPassword("");
      setNewIsAdmin(false);
      setNewSsoOnly(false);
      setNotice(
        `Added ${created.is_admin ? "system administrator (Admin)" : "user"} "${created.username}"${
          created.has_password ? "" : " (SSO only; linked on their first SSO sign-in)"
        }`,
      );
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        onUnauthorized();
        return;
      }
      setFormError(err instanceof Error ? err.message : "Failed to add user");
    } finally {
      setCreating(false);
    }
  };

  const handleDeleteUser = async (target: User) => {
    setNotice(null);
    setListError(null);
    setDeletingId(target.id);

    try {
      await deleteUser(token, target.id);
      setUsers((prev) => prev.filter((item) => item.id !== target.id));
      setConfirmDeleteId(null);
      setNotice(`Removed user "${target.username}"`);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        onUnauthorized();
        return;
      }
      setListError(err instanceof Error ? err.message : "Failed to remove user");
    } finally {
      setDeletingId(null);
    }
  };

  const handleToggleAdmin = async (target: User) => {
    setNotice(null);
    setListError(null);
    setTogglingAdminId(target.id);
    const nextValue = !target.is_admin;
    try {
      const updated = await updateUserAdmin(token, target.id, nextValue);
      setUsers((prev) => prev.map((item) => (item.id === updated.id ? updated : item)));
      setNotice(
        nextValue
          ? `Made "${target.username}" a system administrator (Admin)`
          : `Revoked Admin privileges from "${target.username}"`,
      );
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        onUnauthorized();
        return;
      }
      setListError(err instanceof Error ? err.message : "Failed to update role");
    } finally {
      setTogglingAdminId(null);
    }
  };

  const handleAssignGroup = async (user: User, groupId: string) => {
    if (!groupId) {
      return;
    }
    const targetGroup = groups.find((g) => g.id === groupId);
    if (!targetGroup) {
      return;
    }
    setNotice(null);
    setListError(null);
    setUpdatingGroupKey(`add:${user.id}:${groupId}`);

    try {
      await addGroupMember(token, groupId, user.id);
      setUsers((prev) =>
        prev.map((item) =>
          item.id === user.id
            ? {
                ...item,
                groups: [...item.groups, { id: targetGroup.id, name: targetGroup.name }].sort(
                  (a, b) => a.name.localeCompare(b.name),
                ),
              }
            : item,
        ),
      );
      setNotice(`Added "${user.username}" to Group "${targetGroup.name}"`);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        onUnauthorized();
        return;
      }
      setListError(err instanceof Error ? err.message : "Failed to assign user Group");
    } finally {
      setUpdatingGroupKey(null);
    }
  };

  const handleRemoveGroup = async (user: User, groupId: string, groupName: string) => {
    setNotice(null);
    setListError(null);
    setUpdatingGroupKey(`remove:${user.id}:${groupId}`);

    try {
      await removeGroupMember(token, groupId, user.id);
      setUsers((prev) =>
        prev.map((item) =>
          item.id === user.id
            ? { ...item, groups: item.groups.filter((g) => g.id !== groupId) }
            : item,
        ),
      );
      setNotice(`Removed "${user.username}" from Group "${groupName}"`);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        onUnauthorized();
        return;
      }
      setListError(err instanceof Error ? err.message : "Failed to remove user Group");
    } finally {
      setUpdatingGroupKey(null);
    }
  };

  return (
    <div className="space-y-6">
      <section className="rounded-2xl border border-slate-800 bg-slate-900/70 p-6">
        <div className="mb-4">
          <h2 className="text-base font-semibold text-white">Add user</h2>
          <p className="mt-1 text-xs text-slate-400">
            Create an account that can sign in to the data platform PDP
          </p>
        </div>

        <form
          onSubmit={(e) => void handleCreateUser(e)}
          className="grid gap-3 sm:grid-cols-[1fr_1fr_auto] sm:items-end"
        >
          <div>
            <label htmlFor="new-username" className="block text-xs font-medium text-slate-300">
              Username
            </label>
            <input
              id="new-username"
              type="text"
              required
              minLength={1}
              maxLength={64}
              value={newUsername}
              onChange={(e) => setNewUsername(e.target.value)}
              placeholder="e.g. alice"
              className="mt-1.5 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white placeholder-slate-500 outline-none transition focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/20"
            />
          </div>

          <div>
            <label htmlFor="new-password" className="block text-xs font-medium text-slate-300">
              Password (at least 4 characters)
            </label>
            <input
              id="new-password"
              type="password"
              required={!newSsoOnly}
              disabled={newSsoOnly}
              maxLength={128}
              value={newPassword}
              onChange={(e) => setNewPassword(e.target.value)}
              minLength={newSsoOnly ? undefined : 4}
              placeholder={newSsoOnly ? "Not needed for SSO-only accounts" : "Enter password"}
              className="mt-1.5 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white placeholder-slate-500 outline-none transition focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/20 disabled:opacity-50"
            />
          </div>

          <button
            type="submit"
            disabled={creating}
            className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white transition hover:bg-indigo-500 disabled:cursor-not-allowed disabled:opacity-60"
          >
            {creating ? "Adding..." : "Add user"}
          </button>

          <label className="flex items-center gap-2 text-xs text-slate-300 sm:col-span-3">
            <input
              type="checkbox"
              checked={newSsoOnly}
              onChange={(e) => {
                setNewSsoOnly(e.target.checked);
                setNewPassword("");
              }}
              className="h-4 w-4 rounded border-slate-700 bg-slate-950 text-indigo-600 focus:ring-indigo-500"
            />
            <span>
              SSO only (no password): the account is linked by username the first time this user
              signs in with SSO
            </span>
          </label>

          <label className="flex items-center gap-2 text-xs text-slate-300 sm:col-span-3">
            <input
              type="checkbox"
              checked={newIsAdmin}
              onChange={(e) => setNewIsAdmin(e.target.checked)}
              className="h-4 w-4 rounded border-slate-700 bg-slate-950 text-indigo-600 focus:ring-indigo-500"
            />
            <span>
              Grant system administrator (Admin) privileges (can view and manage all APPs, data
              Sources, Groups, and users)
            </span>
          </label>
        </form>

        {formError && (
          <div className="mt-3 rounded-lg border border-rose-500/30 bg-rose-500/10 px-3.5 py-2 text-sm text-rose-200">
            {formError}
          </div>
        )}
        {notice && (
          <div className="mt-3 rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-3.5 py-2 text-sm text-emerald-200">
            {notice}
          </div>
        )}
      </section>

      <section className="rounded-2xl border border-slate-800 bg-slate-900/70 p-6">
        <div className="mb-4 flex items-center justify-between gap-4">
          <div>
            <h2 className="text-base font-semibold text-white">Users</h2>
            <p className="mt-1 text-xs text-slate-400">
              {users.length} user(s) in total; manage each user's Groups directly
            </p>
          </div>
          <button
            type="button"
            onClick={() => void loadData()}
            disabled={loading}
            className="rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs font-medium text-slate-200 transition hover:bg-slate-700 disabled:opacity-50"
          >
            {loading ? "Loading..." : "Refresh"}
          </button>
        </div>

        {listError && (
          <div className="mb-4 rounded-lg border border-rose-500/30 bg-rose-500/10 px-3.5 py-2.5 text-sm text-rose-200">
            {listError}
          </div>
        )}

        <div className="overflow-x-auto rounded-xl border border-slate-800">
          <table className="w-full border-collapse text-left text-sm">
            <thead>
              <tr className="border-b border-slate-800 bg-slate-950/70 text-xs uppercase tracking-wider text-slate-400">
                <th className="px-4 py-3 font-medium">Username</th>
                <th className="px-4 py-3 font-medium">Groups</th>
                <th className="px-4 py-3 font-medium">Created</th>
                <th className="px-4 py-3 text-right font-medium">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/80">
              {loading && users.length === 0 ? (
                <tr>
                  <td colSpan={4} className="px-4 py-8 text-center text-slate-400">
                    Loading users...
                  </td>
                </tr>
              ) : users.length === 0 ? (
                <tr>
                  <td colSpan={4} className="px-4 py-8 text-center text-slate-400">
                    No users yet
                  </td>
                </tr>
              ) : (
                users.map((user) => {
                  const isSelf = user.id === currentUser.id;
                  const isConfirming = confirmDeleteId === user.id;
                  const isDeleting = deletingId === user.id;
                  const assignedGroupIds = new Set(user.groups.map((g) => g.id));
                  const availableGroups = groups.filter((g) => !assignedGroupIds.has(g.id));

                  return (
                    <tr key={user.id} className="bg-slate-950/30 transition hover:bg-slate-900/60">
                      <td className="px-4 py-3 font-medium text-white">
                        <div className="flex flex-wrap items-center gap-2">
                          <span>{user.username}</span>
                          {user.is_admin ? (
                            <span className="rounded-full bg-amber-500/15 px-2 py-0.5 text-[11px] font-semibold text-amber-300 ring-1 ring-amber-500/30">
                              Admin
                            </span>
                          ) : (
                            <span className="rounded-full bg-slate-800 px-2 py-0.5 text-[11px] font-medium text-slate-400">
                              Standard user
                            </span>
                          )}
                          {user.sso_linked ? (
                            <span className="rounded-full bg-sky-500/15 px-2 py-0.5 text-[11px] font-medium text-sky-300 ring-1 ring-sky-500/30">
                              SSO
                            </span>
                          ) : (
                            !user.has_password && (
                              <span className="rounded-full bg-slate-800 px-2 py-0.5 text-[11px] font-medium text-sky-300/80 ring-1 ring-sky-500/20">
                                SSO only · awaiting first sign-in
                              </span>
                            )
                          )}
                          {isSelf && (
                            <span className="rounded-full bg-indigo-500/15 px-2 py-0.5 text-[11px] font-medium text-indigo-300 ring-1 ring-indigo-500/30">
                              You
                            </span>
                          )}
                        </div>
                        <p className="mt-0.5 font-mono text-[11px] font-normal text-slate-500">
                          {user.id}
                        </p>
                      </td>
                      <td className="px-4 py-3">
                        <div className="flex flex-wrap items-center gap-1.5">
                          {user.groups.map((group) => {
                            const isBusy = updatingGroupKey === `remove:${user.id}:${group.id}`;
                            return (
                              <span
                                key={group.id}
                                className="inline-flex items-center gap-1 rounded-full border border-indigo-500/30 bg-indigo-500/10 px-2 py-0.5 text-xs font-medium text-indigo-200"
                              >
                                <span>{group.name}</span>
                                <button
                                  type="button"
                                  disabled={isBusy}
                                  onClick={() => void handleRemoveGroup(user, group.id, group.name)}
                                  title={`Remove ${user.username} from ${group.name}`}
                                  className="rounded-full px-1 text-indigo-300 transition hover:bg-indigo-500/30 hover:text-white disabled:opacity-50"
                                >
                                  ×
                                </button>
                              </span>
                            );
                          })}
                          {availableGroups.length > 0 ? (
                            <select
                              aria-label={`Add a Group for ${user.username}`}
                              value=""
                              disabled={updatingGroupKey?.startsWith(`add:${user.id}:`) ?? false}
                              onChange={(e) => void handleAssignGroup(user, e.target.value)}
                              className="rounded-md border border-slate-700 bg-slate-900 px-2 py-0.5 text-xs text-slate-300 outline-none transition hover:border-indigo-500 focus:border-indigo-500"
                            >
                              <option value="">+ Add Group</option>
                              {availableGroups.map((group) => (
                                <option key={group.id} value={group.id}>
                                  {group.name}
                                </option>
                              ))}
                            </select>
                          ) : user.groups.length === 0 ? (
                            <span className="text-xs text-slate-500">
                              {groups.length === 0 ? "No Groups yet" : "None"}
                            </span>
                          ) : null}
                        </div>
                      </td>
                      <td className="px-4 py-3 text-xs text-slate-400">
                        {formatDateTime(user.created_at)}
                      </td>
                      <td className="px-4 py-3 text-right">
                        {isSelf ? (
                          <span className="text-xs text-slate-500">Current account</span>
                        ) : isConfirming ? (
                          <div className="inline-flex items-center gap-2">
                            <button
                              type="button"
                              disabled={isDeleting}
                              onClick={() => void handleDeleteUser(user)}
                              className="rounded-md bg-rose-600 px-2.5 py-1 text-xs font-medium text-white transition hover:bg-rose-500 disabled:opacity-50"
                            >
                              {isDeleting ? "Removing..." : "Confirm remove"}
                            </button>
                            <button
                              type="button"
                              disabled={isDeleting}
                              onClick={() => setConfirmDeleteId(null)}
                              className="rounded-md border border-slate-700 bg-slate-800 px-2.5 py-1 text-xs font-medium text-slate-300 transition hover:bg-slate-700"
                            >
                              Cancel
                            </button>
                          </div>
                        ) : (
                          <div className="inline-flex items-center gap-2">
                            <button
                              type="button"
                              disabled={togglingAdminId === user.id}
                              onClick={() => void handleToggleAdmin(user)}
                              className={`rounded-md border px-2.5 py-1 text-xs font-medium transition disabled:opacity-50 ${
                                user.is_admin
                                  ? "border-slate-700 bg-slate-800 text-slate-300 hover:bg-slate-700"
                                  : "border-amber-500/30 bg-amber-500/10 text-amber-300 hover:bg-amber-500/20"
                              }`}
                            >
                              {togglingAdminId === user.id
                                ? "Updating..."
                                : user.is_admin
                                  ? "Revoke Admin"
                                  : "Make Admin"}
                            </button>
                            <button
                              type="button"
                              onClick={() => setConfirmDeleteId(user.id)}
                              className="rounded-md border border-rose-500/30 bg-rose-500/10 px-2.5 py-1 text-xs font-medium text-rose-300 transition hover:bg-rose-500/20"
                            >
                              Remove
                            </button>
                          </div>
                        )}
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
