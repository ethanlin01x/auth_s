import { type FormEvent, useCallback, useEffect, useState } from "react";
import { AppApiKeysPanel } from "@/components/AppApiKeysPanel";
import { AppDataGrantsPanel } from "@/components/AppDataGrantsPanel";
import {
  ApiError,
  bindGroupToAction,
  createApp,
  createAppAction,
  deleteApp,
  deleteAppAction,
  listApps,
  listDataSources,
  listGroups,
  listUsers,
  unbindGroupFromAction,
  updateAppAction,
  updateAppOwner,
  type AppActionItem,
  type AppItem,
  type DataSourceItem,
  type GroupItem,
  type User,
} from "@/lib/api";

interface AppManagementProps {
  token: string;
  currentUser: User;
  onUnauthorized: () => void;
}

const PRESET_ACTIONS = ["read", "write", "submit", "management"] as const;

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
  const [groups, setGroups] = useState<GroupItem[]>([]);
  const [dataSources, setDataSources] = useState<DataSourceItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [listError, setListError] = useState<string | null>(null);

  const [newName, setNewName] = useState("");
  const [ownerId, setOwnerId] = useState(currentUser.id);
  const [creating, setCreating] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);
  const [busyKey, setBusyKey] = useState<string | null>(null);
  const [actionInputByApp, setActionInputByApp] = useState<Record<string, string>>({});

  const loadData = useCallback(async () => {
    setLoading(true);
    setListError(null);
    try {
      const [appsData, usersData, groupsData, sourcesData] = await Promise.all([
        listApps(token),
        currentUser.is_admin ? listUsers(token) : Promise.resolve<User[]>([]),
        listGroups(token),
        listDataSources(token),
      ]);
      setApps(appsData);
      setUsers(usersData);
      setGroups(groupsData);
      setDataSources(sourcesData);
      if (currentUser.is_admin) {
        setOwnerId((prev) =>
          usersData.some((u) => u.id === prev) ? prev : (usersData[0]?.id ?? currentUser.id),
        );
      }
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        onUnauthorized();
        return;
      }
      setListError(err instanceof Error ? err.message : "無法載入 APP 清單");
    } finally {
      setLoading(false);
    }
  }, [token, currentUser.id, currentUser.is_admin, onUnauthorized]);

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

  const handleChangeAppOwner = async (appItem: AppItem, nextOwnerId: string) => {
    if (!nextOwnerId || nextOwnerId === appItem.owner_id) {
      return;
    }
    setNotice(null);
    setListError(null);
    setBusyKey(`owner-app:${appItem.id}`);

    try {
      const updated = await updateAppOwner(token, appItem.id, nextOwnerId);
      setApps((prev) => prev.map((item) => (item.id === updated.id ? updated : item)));
      setNotice(`已將 APP「${updated.name}」的 Owner 更換為「${updated.owner_username}」`);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        onUnauthorized();
        return;
      }
      setListError(err instanceof Error ? err.message : "更換 APP Owner 失敗");
    } finally {
      setBusyKey(null);
    }
  };

  const handleDeleteApp = async (target: AppItem) => {
    setNotice(null);
    setListError(null);
    setBusyKey(`delete-app:${target.id}`);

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
      setBusyKey(null);
    }
  };

  const handleAddAction = async (appItem: AppItem, rawName: string) => {
    const cleaned = rawName.trim().toLowerCase();
    if (!cleaned) {
      return;
    }
    setNotice(null);
    setListError(null);
    setBusyKey(`add-action:${appItem.id}:${cleaned}`);

    try {
      const created = await createAppAction(token, appItem.id, cleaned);
      setApps((prev) =>
        prev.map((item) =>
          item.id === appItem.id
            ? {
                ...item,
                actions: [...item.actions, created].sort((a, b) => a.name.localeCompare(b.name)),
              }
            : item,
        ),
      );
      setActionInputByApp((prev) => ({ ...prev, [appItem.id]: "" }));
      setNotice(`已為 APP「${appItem.name}」新增 Action「${created.name}」`);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        onUnauthorized();
        return;
      }
      setListError(err instanceof Error ? err.message : "新增 Action 失敗");
    } finally {
      setBusyKey(null);
    }
  };

  const handleDeleteAction = async (appItem: AppItem, action: AppActionItem) => {
    setNotice(null);
    setListError(null);
    setBusyKey(`delete-action:${action.id}`);

    try {
      await deleteAppAction(token, appItem.id, action.id);
      setApps((prev) =>
        prev.map((item) =>
          item.id === appItem.id
            ? { ...item, actions: item.actions.filter((a) => a.id !== action.id) }
            : item,
        ),
      );
      setNotice(`已移除 APP「${appItem.name}」的 Action「${action.name}」`);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        onUnauthorized();
        return;
      }
      setListError(err instanceof Error ? err.message : "移除 Action 失敗");
    } finally {
      setBusyKey(null);
    }
  };

  const handleBindGroup = async (appItem: AppItem, action: AppActionItem, groupId: string) => {
    if (!groupId) {
      return;
    }
    setNotice(null);
    setListError(null);
    setBusyKey(`bind:${action.id}:${groupId}`);

    try {
      const updated = await bindGroupToAction(token, appItem.id, action.id, groupId);
      setApps((prev) =>
        prev.map((item) =>
          item.id === appItem.id
            ? {
                ...item,
                actions: item.actions.map((a) => (a.id === updated.id ? updated : a)),
              }
            : item,
        ),
      );
      const groupName = groups.find((g) => g.id === groupId)?.name ?? groupId;
      setNotice(`已將 Group「${groupName}」綁定至 ${appItem.name} / ${action.name}`);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        onUnauthorized();
        return;
      }
      setListError(err instanceof Error ? err.message : "綁定 Group 失敗");
    } finally {
      setBusyKey(null);
    }
  };

  const handleUnbindGroup = async (
    appItem: AppItem,
    action: AppActionItem,
    groupId: string,
    groupName: string,
  ) => {
    setNotice(null);
    setListError(null);
    setBusyKey(`unbind:${action.id}:${groupId}`);

    try {
      await unbindGroupFromAction(token, appItem.id, action.id, groupId);
      setApps((prev) =>
        prev.map((item) =>
          item.id === appItem.id
            ? {
                ...item,
                actions: item.actions.map((a) =>
                  a.id === action.id
                    ? { ...a, groups: a.groups.filter((g) => g.id !== groupId) }
                    : a,
                ),
              }
            : item,
        ),
      );
      setNotice(`已解除 Group「${groupName}」在 ${appItem.name} / ${action.name} 的權限`);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        onUnauthorized();
        return;
      }
      setListError(err instanceof Error ? err.message : "解除綁定 Group 失敗");
    } finally {
      setBusyKey(null);
    }
  };

  const handleTogglePublic = async (appItem: AppItem, action: AppActionItem) => {
    setNotice(null);
    setListError(null);
    setBusyKey(`public:${action.id}`);

    const nextValue = !action.is_public;
    try {
      const updated = await updateAppAction(token, appItem.id, action.id, nextValue);
      setApps((prev) =>
        prev.map((item) =>
          item.id === appItem.id
            ? {
                ...item,
                actions: item.actions.map((a) => (a.id === updated.id ? updated : a)),
              }
            : item,
        ),
      );
      setNotice(
        nextValue
          ? `已將 ${appItem.name} / ${action.name} 設為「所有人可用 (user:*)」`
          : `已取消 ${appItem.name} / ${action.name} 的「所有人可用」設定`,
      );
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        onUnauthorized();
        return;
      }
      setListError(err instanceof Error ? err.message : "更新公開設定失敗");
    } finally {
      setBusyKey(null);
    }
  };

  return (
    <div className="space-y-6">
      {currentUser.is_admin && (
        <section className="rounded-2xl border border-slate-800 bg-slate-900/70 p-6">
          <div className="mb-4">
            <h2 className="text-base font-semibold text-white">新增 APP</h2>
            <p className="mt-1 text-xs text-slate-400">
              註冊受資料平台 PDP 納管的應用程式並指派 Owner（僅 Admin 可建立或刪除 APP）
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
        </section>
      )}

      {notice && (
        <div className="rounded-xl border border-emerald-500/30 bg-emerald-500/10 px-4 py-3 text-sm text-emerald-200">
          {notice}
        </div>
      )}

      <section className="rounded-2xl border border-slate-800 bg-slate-900/70 p-6">
        <div className="mb-4 flex items-center justify-between gap-4">
          <div>
            <h2 className="text-base font-semibold text-white">APP 清單與 Action 權限設定</h2>
            <p className="mt-1 text-xs text-slate-400">
              {currentUser.is_admin
                ? `共 ${apps.length} 個 APP；可為每個 APP 定義支援的 Action 並綁定授權 Group`
                : `僅顯示您擔任 Owner 的 APP（共 ${apps.length} 個）；可管理支援的 Action 與授權 Group`}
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

        {loading && apps.length === 0 ? (
          <div className="rounded-xl border border-slate-800 bg-slate-950/30 px-4 py-8 text-center text-sm text-slate-400">
            載入 APP 清單中...
          </div>
        ) : apps.length === 0 ? (
          <div className="rounded-xl border border-slate-800 bg-slate-950/30 px-4 py-8 text-center text-sm text-slate-400">
            {currentUser.is_admin
              ? "尚未建立任何 APP，請從上方表單新增"
              : "您目前尚未擔任任何 APP 的 Owner，請聯繫系統管理員指派"}
          </div>
        ) : (
          <div className="space-y-4">
            {apps.map((appItem) => {
              const isConfirming = confirmDeleteId === appItem.id;
              const isDeletingApp = busyKey === `delete-app:${appItem.id}`;
              const existingActionNames = new Set(appItem.actions.map((a) => a.name));
              const availablePresets = PRESET_ACTIONS.filter((p) => !existingActionNames.has(p));
              const customActionInput = actionInputByApp[appItem.id] ?? "";

              return (
                <div
                  key={appItem.id}
                  className="rounded-xl border border-slate-800 bg-slate-950/40 p-5"
                >
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div>
                      <div className="flex flex-wrap items-center gap-2.5">
                        <h3 className="text-base font-semibold text-white">{appItem.name}</h3>
                        {currentUser.is_admin && users.length > 0 ? (
                          <label className="inline-flex items-center gap-1.5 rounded-full bg-slate-800 px-2.5 py-0.5 text-xs text-slate-300">
                            <span>Owner:</span>
                            <select
                              aria-label={`變更 ${appItem.name} 的 Owner`}
                              value={appItem.owner_id}
                              disabled={busyKey === `owner-app:${appItem.id}`}
                              onChange={(e) => void handleChangeAppOwner(appItem, e.target.value)}
                              className="rounded bg-slate-900 px-1.5 py-0.5 text-xs font-semibold text-white outline-none ring-1 ring-slate-700 transition hover:ring-indigo-500 focus:ring-indigo-500 disabled:opacity-50"
                            >
                              {users.map((user) => (
                                <option key={user.id} value={user.id}>
                                  {user.username}
                                </option>
                              ))}
                            </select>
                          </label>
                        ) : (
                          <span className="rounded-full bg-slate-800 px-2.5 py-0.5 text-xs text-slate-300">
                            Owner: <strong className="text-white">{appItem.owner_username}</strong>
                          </span>
                        )}
                        <span className="rounded-full bg-indigo-500/10 px-2.5 py-0.5 text-xs text-indigo-300 ring-1 ring-indigo-500/20">
                          {appItem.actions.length} 個 Actions
                        </span>
                      </div>
                      <p className="mt-1 font-mono text-[11px] text-slate-500">
                        {appItem.id} · 建立於 {formatDateTime(appItem.created_at)}
                      </p>
                    </div>

                    {currentUser.is_admin && (
                      <div>
                        {isConfirming ? (
                          <div className="inline-flex items-center gap-2">
                            <button
                              type="button"
                              disabled={isDeletingApp}
                              onClick={() => void handleDeleteApp(appItem)}
                              className="rounded-md bg-rose-600 px-2.5 py-1 text-xs font-medium text-white transition hover:bg-rose-500 disabled:opacity-50"
                            >
                              {isDeletingApp ? "刪除中..." : "確認刪除"}
                            </button>
                            <button
                              type="button"
                              disabled={isDeletingApp}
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
                            刪除 APP
                          </button>
                        )}
                      </div>
                    )}
                  </div>

                  {/* Add Action bar */}
                  <div className="mt-4 rounded-lg border border-slate-800/80 bg-slate-900/50 p-3.5">
                    <div className="flex flex-wrap items-center gap-2">
                      <input
                        type="text"
                        aria-label={`為 ${appItem.name} 新增 Action`}
                        value={customActionInput}
                        onChange={(e) =>
                          setActionInputByApp((prev) => ({
                            ...prev,
                            [appItem.id]: e.target.value,
                          }))
                        }
                        onKeyDown={(e) => {
                          if (e.key === "Enter") {
                            e.preventDefault();
                            void handleAddAction(appItem, customActionInput);
                          }
                        }}
                        placeholder="輸入自訂 Action（例如 read, write, submit, management）"
                        className="min-w-[240px] flex-1 rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-white placeholder-slate-500 outline-none focus:border-indigo-500"
                      />
                      <button
                        type="button"
                        disabled={!customActionInput.trim() || busyKey?.startsWith(`add-action:${appItem.id}:`)}
                        onClick={() => void handleAddAction(appItem, customActionInput)}
                        className="rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-medium text-white transition hover:bg-indigo-500 disabled:opacity-50"
                      >
                        + 新增 Action
                      </button>
                    </div>

                    {availablePresets.length > 0 && (
                      <div className="mt-2.5 flex flex-wrap items-center gap-1.5">
                        <span className="text-[11px] text-slate-500">常用快速新增：</span>
                        {availablePresets.map((preset) => (
                          <button
                            key={preset}
                            type="button"
                            disabled={busyKey === `add-action:${appItem.id}:${preset}`}
                            onClick={() => void handleAddAction(appItem, preset)}
                            className="rounded-full border border-slate-700 bg-slate-800/80 px-2.5 py-0.5 text-[11px] font-medium text-slate-300 transition hover:border-indigo-500/50 hover:text-white disabled:opacity-50"
                          >
                            + {preset}
                          </button>
                        ))}
                      </div>
                    )}
                  </div>

                  {/* Actions & Group Bindings list */}
                  <div className="mt-4">
                    {appItem.actions.length === 0 ? (
                      <p className="text-xs text-slate-500">
                        此 APP 尚未設定支援的 Action，請由上方新增。
                      </p>
                    ) : (
                      <div className="divide-y divide-slate-800/70 rounded-lg border border-slate-800">
                        {appItem.actions.map((action) => {
                          const boundGroupIds = new Set(action.groups.map((g) => g.id));
                          const availableGroups = groups.filter((g) => !boundGroupIds.has(g.id));
                          const isDeletingAction = busyKey === `delete-action:${action.id}`;
                          const isTogglingPublic = busyKey === `public:${action.id}`;

                          return (
                            <div
                              key={action.id}
                              className="flex flex-wrap items-center justify-between gap-3 bg-slate-950/30 px-3.5 py-2.5"
                            >
                              <div className="flex flex-wrap items-center gap-2.5">
                                <span className="rounded-md border border-amber-500/30 bg-amber-500/10 px-2.5 py-0.5 font-mono text-xs font-semibold text-amber-200">
                                  {action.name}
                                </span>

                                <button
                                  type="button"
                                  disabled={isTogglingPublic}
                                  onClick={() => void handleTogglePublic(appItem, action)}
                                  title="切換是否透過 SpiceDB user:* 讓所有使用者預設皆可使用此 Action"
                                  className={`rounded-full px-2.5 py-0.5 text-xs font-medium transition disabled:opacity-50 ${
                                    action.is_public
                                      ? "border border-sky-500/40 bg-sky-500/15 text-sky-200 hover:bg-sky-500/25"
                                      : "border border-slate-700 bg-slate-900 text-slate-400 hover:border-sky-500/40 hover:text-sky-200"
                                  }`}
                                >
                                  {isTogglingPublic
                                    ? "更新中..."
                                    : action.is_public
                                      ? "所有人可用 (user:*)"
                                      : "設為所有人可用"}
                                </button>

                                <div className="flex flex-wrap items-center gap-1.5">
                                  {action.groups.map((group) => {
                                    const isUnbinding =
                                      busyKey === `unbind:${action.id}:${group.id}`;
                                    return (
                                      <span
                                        key={group.id}
                                        className="inline-flex items-center gap-1 rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2 py-0.5 text-xs font-medium text-emerald-200"
                                      >
                                        <span>{group.name}</span>
                                        <button
                                          type="button"
                                          disabled={isUnbinding}
                                          onClick={() =>
                                            void handleUnbindGroup(
                                              appItem,
                                              action,
                                              group.id,
                                              group.name,
                                            )
                                          }
                                          title={`解除 ${group.name} 的 ${action.name} 權限`}
                                          className="rounded-full px-1 text-emerald-300 transition hover:bg-emerald-500/30 hover:text-white disabled:opacity-50"
                                        >
                                          ×
                                        </button>
                                      </span>
                                    );
                                  })}

                                  {availableGroups.length > 0 ? (
                                    <select
                                      aria-label={`為 ${appItem.name} 的 ${action.name} 綁定 Group`}
                                      value=""
                                      disabled={busyKey?.startsWith(`bind:${action.id}:`) ?? false}
                                      onChange={(e) =>
                                        void handleBindGroup(appItem, action, e.target.value)
                                      }
                                      className="rounded-md border border-slate-700 bg-slate-900 px-2 py-0.5 text-xs text-slate-300 outline-none transition hover:border-emerald-500 focus:border-emerald-500"
                                    >
                                      <option value="">+ 綁定 Group</option>
                                      {availableGroups.map((group) => (
                                        <option key={group.id} value={group.id}>
                                          {group.name}
                                        </option>
                                      ))}
                                    </select>
                                  ) : action.groups.length === 0 ? (
                                    <span className="text-xs text-slate-500">
                                      尚未建立 Group（請先至「群組設定」建立）
                                    </span>
                                  ) : null}
                                </div>
                              </div>

                              <button
                                type="button"
                                disabled={isDeletingAction}
                                onClick={() => void handleDeleteAction(appItem, action)}
                                className="rounded px-2 py-0.5 text-xs text-slate-400 transition hover:bg-rose-500/10 hover:text-rose-300 disabled:opacity-50"
                              >
                                {isDeletingAction ? "移除中..." : "移除 Action"}
                              </button>
                            </div>
                          );
                        })}
                      </div>
                    )}
                  </div>

                  {/* APP -> Data Source/Resource/Document grants */}
                  <AppDataGrantsPanel
                    token={token}
                    currentUser={currentUser}
                    appId={appItem.id}
                    appName={appItem.name}
                    dataSources={dataSources}
                    onUnauthorized={onUnauthorized}
                    onNotice={(msg) => {
                      setListError(null);
                      setNotice(msg);
                    }}
                    onError={(msg) => {
                      setNotice(null);
                      setListError(msg);
                    }}
                  />

                  {/* APP API Keys */}
                  <AppApiKeysPanel
                    token={token}
                    appId={appItem.id}
                    appName={appItem.name}
                    onUnauthorized={onUnauthorized}
                    onNotice={(msg) => {
                      setListError(null);
                      setNotice(msg);
                    }}
                    onError={(msg) => {
                      setNotice(null);
                      setListError(msg);
                    }}
                  />
                </div>
              );
            })}
          </div>
        )}
      </section>
    </div>
  );
}
