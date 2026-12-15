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
  return date.toLocaleString("zh-TW", {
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
      setListError(err instanceof Error ? err.message : "無法載入使用者清單");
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
      const created = await createUser(token, newUsername.trim(), newPassword, newIsAdmin);
      setUsers((prev) => [...prev, created]);
      setNewUsername("");
      setNewPassword("");
      setNewIsAdmin(false);
      setNotice(
        `已新增${created.is_admin ? "系統管理員 (Admin)" : "使用者"}「${created.username}」`,
      );
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        onUnauthorized();
        return;
      }
      setFormError(err instanceof Error ? err.message : "新增使用者失敗");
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
      setNotice(`已移除使用者「${target.username}」`);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        onUnauthorized();
        return;
      }
      setListError(err instanceof Error ? err.message : "移除使用者失敗");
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
          ? `已將「${target.username}」設為系統管理員 (Admin)`
          : `已取消「${target.username}」的 Admin 權限`,
      );
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        onUnauthorized();
        return;
      }
      setListError(err instanceof Error ? err.message : "更新角色權限失敗");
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
      setNotice(`已將「${user.username}」加入 Group「${targetGroup.name}」`);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        onUnauthorized();
        return;
      }
      setListError(err instanceof Error ? err.message : "設定使用者 Group 失敗");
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
      setNotice(`已將「${user.username}」移出 Group「${groupName}」`);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        onUnauthorized();
        return;
      }
      setListError(err instanceof Error ? err.message : "移除使用者 Group 失敗");
    } finally {
      setUpdatingGroupKey(null);
    }
  };

  return (
    <div className="space-y-6">
      <section className="rounded-2xl border border-slate-800 bg-slate-900/70 p-6">
        <div className="mb-4">
          <h2 className="text-base font-semibold text-white">新增使用者</h2>
          <p className="mt-1 text-xs text-slate-400">建立可登入資料平台 PDP 的帳號與密碼</p>
        </div>

        <form
          onSubmit={(e) => void handleCreateUser(e)}
          className="grid gap-3 sm:grid-cols-[1fr_1fr_auto] sm:items-end"
        >
          <div>
            <label htmlFor="new-username" className="block text-xs font-medium text-slate-300">
              帳號
            </label>
            <input
              id="new-username"
              type="text"
              required
              minLength={1}
              maxLength={64}
              value={newUsername}
              onChange={(e) => setNewUsername(e.target.value)}
              placeholder="例如 alice"
              className="mt-1.5 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white placeholder-slate-500 outline-none transition focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/20"
            />
          </div>

          <div>
            <label htmlFor="new-password" className="block text-xs font-medium text-slate-300">
              密碼（至少 4 碼）
            </label>
            <input
              id="new-password"
              type="password"
              required
              minLength={4}
              maxLength={128}
              value={newPassword}
              onChange={(e) => setNewPassword(e.target.value)}
              placeholder="輸入密碼"
              className="mt-1.5 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white placeholder-slate-500 outline-none transition focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/20"
            />
          </div>

          <button
            type="submit"
            disabled={creating}
            className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white transition hover:bg-indigo-500 disabled:cursor-not-allowed disabled:opacity-60"
          >
            {creating ? "新增中..." : "新增使用者"}
          </button>

          <label className="flex items-center gap-2 text-xs text-slate-300 sm:col-span-3">
            <input
              type="checkbox"
              checked={newIsAdmin}
              onChange={(e) => setNewIsAdmin(e.target.checked)}
              className="h-4 w-4 rounded border-slate-700 bg-slate-950 text-indigo-600 focus:ring-indigo-500"
            />
            <span>授予系統管理員 (Admin) 權限（可檢視並管理全系統所有 APP、資料 Source、群組與使用者）</span>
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
            <h2 className="text-base font-semibold text-white">使用者清單</h2>
            <p className="mt-1 text-xs text-slate-400">
              共 {users.length} 位使用者，可直接管理各使用者所屬 Group
            </p>
          </div>
          <button
            type="button"
            onClick={() => void loadData()}
            disabled={loading}
            className="rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs font-medium text-slate-200 transition hover:bg-slate-700 disabled:opacity-50"
          >
            {loading ? "載入中..." : "重新整理"}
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
                <th className="px-4 py-3 font-medium">帳號</th>
                <th className="px-4 py-3 font-medium">所屬 Group</th>
                <th className="px-4 py-3 font-medium">建立時間</th>
                <th className="px-4 py-3 text-right font-medium">操作</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/80">
              {loading && users.length === 0 ? (
                <tr>
                  <td colSpan={4} className="px-4 py-8 text-center text-slate-400">
                    載入使用者清單中...
                  </td>
                </tr>
              ) : users.length === 0 ? (
                <tr>
                  <td colSpan={4} className="px-4 py-8 text-center text-slate-400">
                    目前沒有任何使用者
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
                              一般使用者
                            </span>
                          )}
                          {isSelf && (
                            <span className="rounded-full bg-indigo-500/15 px-2 py-0.5 text-[11px] font-medium text-indigo-300 ring-1 ring-indigo-500/30">
                              目前登入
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
                            const isBusy =
                              updatingGroupKey === `remove:${user.id}:${group.id}`;
                            return (
                              <span
                                key={group.id}
                                className="inline-flex items-center gap-1 rounded-full border border-indigo-500/30 bg-indigo-500/10 px-2 py-0.5 text-xs font-medium text-indigo-200"
                              >
                                <span>{group.name}</span>
                                <button
                                  type="button"
                                  disabled={isBusy}
                                  onClick={() =>
                                    void handleRemoveGroup(user, group.id, group.name)
                                  }
                                  title={`將 ${user.username} 移出 ${group.name}`}
                                  className="rounded-full px-1 text-indigo-300 transition hover:bg-indigo-500/30 hover:text-white disabled:opacity-50"
                                >
                                  ×
                                </button>
                              </span>
                            );
                          })}
                          {availableGroups.length > 0 ? (
                            <select
                              aria-label={`為 ${user.username} 新增 Group`}
                              value=""
                              disabled={updatingGroupKey?.startsWith(`add:${user.id}:`) ?? false}
                              onChange={(e) => void handleAssignGroup(user, e.target.value)}
                              className="rounded-md border border-slate-700 bg-slate-900 px-2 py-0.5 text-xs text-slate-300 outline-none transition hover:border-indigo-500 focus:border-indigo-500"
                            >
                              <option value="">+ 加入 Group</option>
                              {availableGroups.map((group) => (
                                <option key={group.id} value={group.id}>
                                  {group.name}
                                </option>
                              ))}
                            </select>
                          ) : user.groups.length === 0 ? (
                            <span className="text-xs text-slate-500">
                              {groups.length === 0 ? "尚未建立 Group" : "無"}
                            </span>
                          ) : null}
                        </div>
                      </td>
                      <td className="px-4 py-3 text-xs text-slate-400">
                        {formatDateTime(user.created_at)}
                      </td>
                      <td className="px-4 py-3 text-right">
                        {isSelf ? (
                          <span className="text-xs text-slate-500">目前登入帳號</span>
                        ) : isConfirming ? (
                          <div className="inline-flex items-center gap-2">
                            <button
                              type="button"
                              disabled={isDeleting}
                              onClick={() => void handleDeleteUser(user)}
                              className="rounded-md bg-rose-600 px-2.5 py-1 text-xs font-medium text-white transition hover:bg-rose-500 disabled:opacity-50"
                            >
                              {isDeleting ? "移除中..." : "確認移除"}
                            </button>
                            <button
                              type="button"
                              disabled={isDeleting}
                              onClick={() => setConfirmDeleteId(null)}
                              className="rounded-md border border-slate-700 bg-slate-800 px-2.5 py-1 text-xs font-medium text-slate-300 transition hover:bg-slate-700"
                            >
                              取消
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
                                ? "更新中..."
                                : user.is_admin
                                  ? "取消 Admin"
                                  : "設為 Admin"}
                            </button>
                            <button
                              type="button"
                              onClick={() => setConfirmDeleteId(user.id)}
                              className="rounded-md border border-rose-500/30 bg-rose-500/10 px-2.5 py-1 text-xs font-medium text-rose-300 transition hover:bg-rose-500/20"
                            >
                              移除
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
