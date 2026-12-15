import { type FormEvent, useCallback, useEffect, useState } from "react";
import {
  ApiError,
  createApp,
  deleteApp,
  listApps,
  listUsers,
  type AppItem,
  type User,
} from "@/lib/api";

interface AppManagementProps {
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

export function AppManagement({ token, currentUser, onUnauthorized }: AppManagementProps) {
  const [apps, setApps] = useState<AppItem[]>([]);
  const [users, setUsers] = useState<User[]>([]);
  const [loading, setLoading] = useState(true);
  const [listError, setListError] = useState<string | null>(null);

  const [newName, setNewName] = useState("");
  const [ownerId, setOwnerId] = useState(currentUser.id);
  const [creating, setCreating] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);

  const loadData = useCallback(async () => {
    setLoading(true);
    setListError(null);
    try {
      const [appsData, usersData] = await Promise.all([listApps(token), listUsers(token)]);
      setApps(appsData);
      setUsers(usersData);
      setOwnerId((prev) =>
        usersData.some((u) => u.id === prev) ? prev : (usersData[0]?.id ?? currentUser.id),
      );
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        onUnauthorized();
        return;
      }
      setListError(err instanceof Error ? err.message : "無法載入 APP 清單");
    } finally {
      setLoading(false);
    }
  }, [token, currentUser.id, onUnauthorized]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  const handleCreateApp = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setFormError(null);
    setNotice(null);
    setCreating(true);

    try {
      const created = await createApp(token, newName.trim(), ownerId);
      setApps((prev) => [...prev, created]);
      setNewName("");
      setNotice(`已建立 APP「${created.name}」（Owner: ${created.owner_username}）`);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        onUnauthorized();
        return;
      }
      setFormError(err instanceof Error ? err.message : "建立 APP 失敗");
    } finally {
      setCreating(false);
    }
  };

  const handleDeleteApp = async (target: AppItem) => {
    setNotice(null);
    setListError(null);
    setDeletingId(target.id);

    try {
      await deleteApp(token, target.id);
      setApps((prev) => prev.filter((item) => item.id !== target.id));
      setConfirmDeleteId(null);
      setNotice(`已刪除 APP「${target.name}」`);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        onUnauthorized();
        return;
      }
      setListError(err instanceof Error ? err.message : "刪除 APP 失敗");
    } finally {
      setDeletingId(null);
    }
  };

  return (
    <div className="space-y-6">
      <section className="rounded-2xl border border-slate-800 bg-slate-900/70 p-6">
        <div className="mb-4">
          <h2 className="text-base font-semibold text-white">新增 APP</h2>
          <p className="mt-1 text-xs text-slate-400">
            註冊受資料平台 PDP 納管的應用程式並指派 Owner
          </p>
        </div>

        <form
          onSubmit={(e) => void handleCreateApp(e)}
          className="grid gap-3 sm:grid-cols-[1fr_1fr_auto] sm:items-end"
        >
          <div>
            <label htmlFor="app-name" className="block text-xs font-medium text-slate-300">
              APP 名稱
            </label>
            <input
              id="app-name"
              type="text"
              required
              minLength={1}
              maxLength={100}
              value={newName}
              onChange={(e) => setNewName(e.target.value)}
              placeholder="例如 analytics-bi"
              className="mt-1.5 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white placeholder-slate-500 outline-none transition focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/20"
            />
          </div>

          <div>
            <label htmlFor="app-owner" className="block text-xs font-medium text-slate-300">
              Owner
            </label>
            <select
              id="app-owner"
              value={ownerId}
              onChange={(e) => setOwnerId(e.target.value)}
              disabled={users.length === 0}
              className="mt-1.5 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white outline-none transition focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/20 disabled:opacity-50"
            >
              {users.map((user) => (
                <option key={user.id} value={user.id}>
                  {user.username}
                  {user.id === currentUser.id ? "（目前登入）" : ""}
                </option>
              ))}
            </select>
          </div>

          <button
            type="submit"
            disabled={creating || users.length === 0}
            className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white transition hover:bg-indigo-500 disabled:cursor-not-allowed disabled:opacity-60"
          >
            {creating ? "建立中..." : "建立 APP"}
          </button>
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
            <h2 className="text-base font-semibold text-white">APP 清單</h2>
            <p className="mt-1 text-xs text-slate-400">共 {apps.length} 個 APP</p>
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
                <th className="px-4 py-3 font-medium">APP 名稱</th>
                <th className="px-4 py-3 font-medium">Owner</th>
                <th className="px-4 py-3 font-medium">APP ID</th>
                <th className="px-4 py-3 font-medium">建立時間</th>
                <th className="px-4 py-3 text-right font-medium">操作</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/80">
              {loading && apps.length === 0 ? (
                <tr>
                  <td colSpan={5} className="px-4 py-8 text-center text-slate-400">
                    載入 APP 清單中...
                  </td>
                </tr>
              ) : apps.length === 0 ? (
                <tr>
                  <td colSpan={5} className="px-4 py-8 text-center text-slate-400">
                    尚未建立任何 APP，請從上方表單新增
                  </td>
                </tr>
              ) : (
                apps.map((appItem) => {
                  const isConfirming = confirmDeleteId === appItem.id;
                  const isDeleting = deletingId === appItem.id;

                  return (
                    <tr
                      key={appItem.id}
                      className="bg-slate-950/30 transition hover:bg-slate-900/60"
                    >
                      <td className="px-4 py-3 font-medium text-white">{appItem.name}</td>
                      <td className="px-4 py-3 text-slate-200">
                        <div className="flex items-center gap-2">
                          <span>{appItem.owner_username}</span>
                          {appItem.owner_id === currentUser.id && (
                            <span className="rounded-full bg-indigo-500/15 px-2 py-0.5 text-[11px] font-medium text-indigo-300 ring-1 ring-indigo-500/30">
                              自己
                            </span>
                          )}
                        </div>
                      </td>
                      <td className="px-4 py-3 font-mono text-xs text-slate-400">{appItem.id}</td>
                      <td className="px-4 py-3 text-xs text-slate-400">
                        {formatDateTime(appItem.created_at)}
                      </td>
                      <td className="px-4 py-3 text-right">
                        {isConfirming ? (
                          <div className="inline-flex items-center gap-2">
                            <button
                              type="button"
                              disabled={isDeleting}
                              onClick={() => void handleDeleteApp(appItem)}
                              className="rounded-md bg-rose-600 px-2.5 py-1 text-xs font-medium text-white transition hover:bg-rose-500 disabled:opacity-50"
                            >
                              {isDeleting ? "刪除中..." : "確認刪除"}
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
                          <button
                            type="button"
                            onClick={() => setConfirmDeleteId(appItem.id)}
                            className="rounded-md border border-rose-500/30 bg-rose-500/10 px-2.5 py-1 text-xs font-medium text-rose-300 transition hover:bg-rose-500/20"
                          >
                            刪除
                          </button>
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
