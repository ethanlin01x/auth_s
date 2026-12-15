import { useCallback, useEffect, useState } from "react";
import {
  ApiError,
  fetchUserAppPermissions,
  listApps,
  listUsers,
  type AppItem,
  type User,
  type UserAppPermissionsResponse,
} from "@/lib/api";

interface PermissionExplorerProps {
  token: string;
  currentUser: User;
  onUnauthorized: () => void;
}

export function PermissionExplorer({
  token,
  currentUser,
  onUnauthorized,
}: PermissionExplorerProps) {
  const [users, setUsers] = useState<User[]>([]);
  const [apps, setApps] = useState<AppItem[]>([]);
  const [selectedUserId, setSelectedUserId] = useState(currentUser.id);
  const [selectedAppId, setSelectedAppId] = useState("");
  const [loadingOptions, setLoadingOptions] = useState(true);

  const [result, setResult] = useState<UserAppPermissionsResponse | null>(null);
  const [querying, setQuerying] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadOptions = useCallback(async () => {
    setLoadingOptions(true);
    setError(null);
    try {
      const [usersData, appsData] = await Promise.all([listUsers(token), listApps(token)]);
      setUsers(usersData);
      setApps(appsData);
      setSelectedUserId((prev) =>
        usersData.some((u) => u.id === prev) ? prev : (usersData[0]?.id ?? ""),
      );
      setSelectedAppId((prev) =>
        appsData.some((a) => a.id === prev) ? prev : (appsData[0]?.id ?? ""),
      );
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        onUnauthorized();
        return;
      }
      setError(err instanceof Error ? err.message : "無法載入使用者與 APP 清單");
    } finally {
      setLoadingOptions(false);
    }
  }, [token, onUnauthorized]);

  useEffect(() => {
    void loadOptions();
  }, [loadOptions]);

  const runQuery = useCallback(
    async (userId: string, appId: string) => {
      if (!userId || !appId) {
        setResult(null);
        return;
      }
      setQuerying(true);
      setError(null);
      try {
        const data = await fetchUserAppPermissions(token, userId, appId);
        setResult(data);
      } catch (err) {
        if (err instanceof ApiError && err.status === 401) {
          onUnauthorized();
          return;
        }
        setResult(null);
        setError(err instanceof Error ? err.message : "查詢權限失敗");
      } finally {
        setQuerying(false);
      }
    },
    [token, onUnauthorized],
  );

  useEffect(() => {
    if (!loadingOptions && selectedUserId && selectedAppId) {
      void runQuery(selectedUserId, selectedAppId);
    }
  }, [loadingOptions, selectedUserId, selectedAppId, runQuery]);

  return (
    <div className="space-y-6">
      <section className="rounded-2xl border border-slate-800 bg-slate-900/70 p-6">
        <div className="mb-4">
          <h2 className="text-base font-semibold text-white">PDP 權限查詢</h2>
          <p className="mt-1 text-xs text-slate-400">
            透過 SpiceDB 即時計算指定 User 在指定 APP 擁有哪些 Action 權限
          </p>
        </div>

        <div className="grid gap-3 sm:grid-cols-[1fr_1fr_auto] sm:items-end">
          <div>
            <label htmlFor="pdp-user" className="block text-xs font-medium text-slate-300">
              使用者 (User)
            </label>
            <select
              id="pdp-user"
              value={selectedUserId}
              onChange={(e) => setSelectedUserId(e.target.value)}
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

          <div>
            <label htmlFor="pdp-app" className="block text-xs font-medium text-slate-300">
              目標 APP
            </label>
            <select
              id="pdp-app"
              value={selectedAppId}
              onChange={(e) => setSelectedAppId(e.target.value)}
              disabled={apps.length === 0}
              className="mt-1.5 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white outline-none transition focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/20 disabled:opacity-50"
            >
              {apps.length === 0 ? (
                <option value="">尚未建立任何 APP</option>
              ) : (
                apps.map((appItem) => (
                  <option key={appItem.id} value={appItem.id}>
                    {appItem.name}
                  </option>
                ))
              )}
            </select>
          </div>

          <button
            type="button"
            disabled={querying || !selectedUserId || !selectedAppId}
            onClick={() => void runQuery(selectedUserId, selectedAppId)}
            className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white transition hover:bg-indigo-500 disabled:cursor-not-allowed disabled:opacity-60"
          >
            {querying ? "查詢中..." : "重新查詢"}
          </button>
        </div>

        {error && (
          <div className="mt-4 rounded-lg border border-rose-500/30 bg-rose-500/10 px-3.5 py-2.5 text-sm text-rose-200">
            {error}
          </div>
        )}
      </section>

      {apps.length === 0 && !loadingOptions ? (
        <section className="rounded-2xl border border-slate-800 bg-slate-900/70 p-8 text-center text-sm text-slate-400">
          請先到「APP 設定」建立至少一個 APP 並設定 Action 與 Group 綁定。
        </section>
      ) : result ? (
        <section className="rounded-2xl border border-slate-800 bg-slate-900/70 p-6">
          <div className="flex flex-wrap items-start justify-between gap-4 border-b border-slate-800 pb-4">
            <div className="space-y-1.5">
              <div className="flex flex-wrap items-center gap-2">
                <h3 className="text-base font-semibold text-white">
                  {result.user.username} → {result.app.name}
                </h3>
                {result.is_owner && (
                  <span className="rounded-full bg-indigo-500/15 px-2.5 py-0.5 text-xs font-medium text-indigo-300 ring-1 ring-indigo-500/30">
                    APP Owner
                  </span>
                )}
                <span className="rounded-full bg-emerald-500/10 px-2.5 py-0.5 text-xs font-medium text-emerald-300 ring-1 ring-emerald-500/20">
                  Engine: {result.engine}
                </span>
              </div>
              <p className="text-xs text-slate-400">
                使用者所屬 Group：
                {result.user.groups.length > 0
                  ? result.user.groups.map((g) => g.name).join("、")
                  : "無"}
              </p>
            </div>

            <div className="text-right">
              <p className="text-xs text-slate-400">有效授權 Actions</p>
              <div className="mt-1.5 flex flex-wrap justify-end gap-1.5">
                {result.allowed_actions.length > 0 ? (
                  result.allowed_actions.map((actionName) => (
                    <span
                      key={actionName}
                      className="rounded-md border border-emerald-500/40 bg-emerald-500/15 px-2.5 py-0.5 font-mono text-xs font-semibold text-emerald-200"
                    >
                      {actionName}
                    </span>
                  ))
                ) : (
                  <span className="rounded-md border border-slate-700 bg-slate-800/80 px-2.5 py-0.5 text-xs text-slate-400">
                    無任何允許的 Action
                  </span>
                )}
              </div>
            </div>
          </div>

          <div className="mt-5 overflow-x-auto rounded-xl border border-slate-800">
            <table className="w-full border-collapse text-left text-sm">
              <thead>
                <tr className="border-b border-slate-800 bg-slate-950/70 text-xs uppercase tracking-wider text-slate-400">
                  <th className="px-4 py-3 font-medium">Action</th>
                  <th className="px-4 py-3 font-medium">PDP 判定</th>
                  <th className="px-4 py-3 font-medium">授權來源</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/80">
                {result.actions.length === 0 ? (
                  <tr>
                    <td colSpan={3} className="px-4 py-8 text-center text-slate-400">
                      此 APP 尚未定義任何 Action
                    </td>
                  </tr>
                ) : (
                  result.actions.map((item) => (
                    <tr key={item.id} className="bg-slate-950/30">
                      <td className="px-4 py-3 font-mono text-xs font-semibold text-white">
                        {item.name}
                      </td>
                      <td className="px-4 py-3">
                        <span
                          className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-xs font-medium ${
                            item.allowed
                              ? "bg-emerald-500/15 text-emerald-300 ring-1 ring-emerald-500/30"
                              : "bg-slate-800 text-slate-400 ring-1 ring-slate-700"
                          }`}
                        >
                          <span
                            className={`h-1.5 w-1.5 rounded-full ${
                              item.allowed ? "bg-emerald-400" : "bg-slate-500"
                            }`}
                          />
                          {item.allowed ? "允許 (Allow)" : "拒絕 (Deny)"}
                        </span>
                      </td>
                      <td className="px-4 py-3">
                        {item.via_public || item.granted_by_groups.length > 0 ? (
                          <div className="flex flex-wrap gap-1.5">
                            {item.via_public && (
                              <span className="rounded-full border border-sky-500/40 bg-sky-500/15 px-2 py-0.5 text-xs font-medium text-sky-200">
                                所有人可用 (user:*)
                              </span>
                            )}
                            {item.granted_by_groups.map((group) => (
                              <span
                                key={group.id}
                                className="rounded-full border border-indigo-500/30 bg-indigo-500/10 px-2 py-0.5 text-xs text-indigo-200"
                              >
                                {group.name}
                              </span>
                            ))}
                          </div>
                        ) : (
                          <span className="text-xs text-slate-500">—</span>
                        )}
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </section>
      ) : null}
    </div>
  );
}
