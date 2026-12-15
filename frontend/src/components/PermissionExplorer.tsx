import { type FormEvent, useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  ApiError,
  fetchUserAppPermissions,
  fetchUserDataPermissions,
  listApps,
  listDataSources,
  listUsers,
  type AppItem,
  type DataSourceItem,
  type DataTargetType,
  type User,
  type UserAppPermissionsResponse,
  type UserDataPermissionsResponse,
} from "@/lib/api";

interface PermissionExplorerProps {
  token: string;
  currentUser: User;
  onUnauthorized: () => void;
}

type ExplorerMode = "app" | "data";

const LEVEL_LABEL: Record<DataTargetType, string> = {
  source: "Source",
  resource: "Resource",
  document: "Document",
};

export function PermissionExplorer({
  token,
  currentUser,
  onUnauthorized,
}: PermissionExplorerProps) {
  const [mode, setMode] = useState<ExplorerMode>("app");

  const [apps, setApps] = useState<AppItem[]>([]);
  const [selectedAppId, setSelectedAppId] = useState("");

  const [dataSources, setDataSources] = useState<DataSourceItem[]>([]);
  const [selectedDataAppId, setSelectedDataAppId] = useState("");
  const [selectedSourceId, setSelectedSourceId] = useState("");
  const [selectedResourceId, setSelectedResourceId] = useState("");
  const [selectedDocumentId, setSelectedDocumentId] = useState("");

  const [loadingTargets, setLoadingTargets] = useState(true);

  const [userInput, setUserInput] = useState(currentUser.username);
  const [activeQueryUser, setActiveQueryUser] = useState(currentUser.username);
  const [suggestions, setSuggestions] = useState<User[]>([]);
  const [searchingUsers, setSearchingUsers] = useState(false);
  const [dropdownOpen, setDropdownOpen] = useState(false);
  const comboboxRef = useRef<HTMLDivElement | null>(null);

  const [appResult, setAppResult] = useState<UserAppPermissionsResponse | null>(null);
  const [dataResult, setDataResult] = useState<UserDataPermissionsResponse | null>(null);
  const [querying, setQuerying] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadTargets = useCallback(async () => {
    setLoadingTargets(true);
    setError(null);
    try {
      const [appsData, sourcesData] = await Promise.all([
        listApps(token),
        listDataSources(token),
      ]);
      setApps(appsData);
      setSelectedAppId((prev) =>
        appsData.some((a) => a.id === prev) ? prev : (appsData[0]?.id ?? ""),
      );
      setDataSources(sourcesData);
      setSelectedSourceId((prev) =>
        sourcesData.some((s) => s.id === prev) ? prev : (sourcesData[0]?.id ?? ""),
      );
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        onUnauthorized();
        return;
      }
      setError(err instanceof Error ? err.message : "無法載入查詢目標清單");
    } finally {
      setLoadingTargets(false);
    }
  }, [token, onUnauthorized]);

  useEffect(() => {
    void loadTargets();
  }, [loadTargets]);

  useEffect(() => {
    const handleClickOutside = (event: MouseEvent) => {
      if (comboboxRef.current && !comboboxRef.current.contains(event.target as Node)) {
        setDropdownOpen(false);
      }
    };
    document.addEventListener("mousedown", handleClickOutside);
    return () => document.removeEventListener("mousedown", handleClickOutside);
  }, []);

  useEffect(() => {
    if (!dropdownOpen) {
      return;
    }
    let active = true;
    const timer = window.setTimeout(() => {
      setSearchingUsers(true);
      void listUsers(token, userInput)
        .then((matched) => {
          if (active) {
            setSuggestions(matched);
          }
        })
        .catch((err) => {
          if (active && err instanceof ApiError && err.status === 401) {
            onUnauthorized();
          }
        })
        .finally(() => {
          if (active) {
            setSearchingUsers(false);
          }
        });
    }, 150);

    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [dropdownOpen, userInput, token, onUnauthorized]);

  const currentSource = useMemo(
    () => dataSources.find((s) => s.id === selectedSourceId) ?? null,
    [dataSources, selectedSourceId],
  );
  const currentResource = useMemo(
    () => currentSource?.resources.find((r) => r.id === selectedResourceId) ?? null,
    [currentSource, selectedResourceId],
  );

  const activeDataTarget = useMemo<{ type: DataTargetType; id: string } | null>(() => {
    if (selectedDocumentId && currentResource?.documents.some((d) => d.id === selectedDocumentId)) {
      return { type: "document", id: selectedDocumentId };
    }
    if (selectedResourceId && currentResource) {
      return { type: "resource", id: selectedResourceId };
    }
    if (selectedSourceId && currentSource) {
      return { type: "source", id: selectedSourceId };
    }
    return null;
  }, [selectedSourceId, selectedResourceId, selectedDocumentId, currentSource, currentResource]);

  const runQuery = useCallback(
    async (userIdentifier: string) => {
      const cleaned = userIdentifier.trim();

      if (mode === "app") {
        if (!cleaned || !selectedAppId) {
          setAppResult(null);
          return;
        }
        setQuerying(true);
        setError(null);
        try {
          const data = await fetchUserAppPermissions(token, cleaned, selectedAppId);
          setAppResult(data);
        } catch (err) {
          if (err instanceof ApiError && err.status === 401) {
            onUnauthorized();
            return;
          }
          setAppResult(null);
          setError(err instanceof Error ? err.message : "查詢 APP 權限失敗");
        } finally {
          setQuerying(false);
        }
      } else {
        if (!activeDataTarget || (!cleaned && !selectedDataAppId)) {
          setDataResult(null);
          return;
        }
        setQuerying(true);
        setError(null);
        try {
          const data = await fetchUserDataPermissions(
            token,
            cleaned || undefined,
            activeDataTarget.type,
            activeDataTarget.id,
            selectedDataAppId || undefined,
          );
          setDataResult(data);
        } catch (err) {
          if (err instanceof ApiError && err.status === 401) {
            onUnauthorized();
            return;
          }
          setDataResult(null);
          setError(err instanceof Error ? err.message : "查詢資料權限失敗");
        } finally {
          setQuerying(false);
        }
      }
    },
    [mode, selectedAppId, selectedDataAppId, activeDataTarget, token, onUnauthorized],
  );

  useEffect(() => {
    if (!loadingTargets && (activeQueryUser.trim() || (mode === "data" && selectedDataAppId))) {
      void runQuery(activeQueryUser);
    }
  }, [loadingTargets, activeQueryUser, mode, selectedDataAppId, runQuery]);

  const handleSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const cleaned = userInput.trim();
    if (mode === "app" && !cleaned) {
      return;
    }
    if (mode === "data" && !cleaned && !selectedDataAppId) {
      return;
    }
    setDropdownOpen(false);
    setActiveQueryUser(cleaned);
    void runQuery(cleaned);
  };

  const handleSelectCandidate = (identifier: string) => {
    setUserInput(identifier);
    setActiveQueryUser(identifier);
    setDropdownOpen(false);
  };

  const trimmedInput = userInput.trim();
  const hasExactMatch = suggestions.some(
    (u) => u.username.toLowerCase() === trimmedInput.toLowerCase() || u.id === trimmedInput,
  );

  const canSubmit =
    mode === "app"
      ? Boolean(trimmedInput && selectedAppId)
      : Boolean(activeDataTarget && (trimmedInput || selectedDataAppId));

  return (
    <div className="space-y-6">
      <section className="rounded-2xl border border-slate-800 bg-slate-900/70 p-6">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-base font-semibold text-white">PDP 權限查詢</h2>
            <p className="mt-1 text-xs text-slate-400">
              支援模糊搜尋平台使用者或輸入外部 User，透過 SpiceDB 即時查詢 APP 或三層資料權限
            </p>
          </div>

          <div className="inline-flex rounded-lg border border-slate-800 bg-slate-950 p-1">
            <button
              type="button"
              onClick={() => setMode("app")}
              className={`rounded-md px-3 py-1 text-xs font-medium transition ${
                mode === "app"
                  ? "bg-indigo-600 text-white"
                  : "text-slate-400 hover:text-slate-200"
              }`}
            >
              APP 權限查詢
            </button>
            <button
              type="button"
              onClick={() => setMode("data")}
              className={`rounded-md px-3 py-1 text-xs font-medium transition ${
                mode === "data"
                  ? "bg-indigo-600 text-white"
                  : "text-slate-400 hover:text-slate-200"
              }`}
            >
              資料權限查詢
            </button>
          </div>
        </div>

        <form onSubmit={handleSubmit} className="space-y-3">
          <div className="grid gap-3 sm:grid-cols-[1fr_auto] sm:items-end">
            <div ref={comboboxRef} className="relative">
              <label htmlFor="pdp-user-search" className="block text-xs font-medium text-slate-300">
                使用者（模糊搜尋或輸入外部 User）
              </label>
              <div className="relative mt-1.5">
                <input
                  id="pdp-user-search"
                  type="text"
                  autoComplete="off"
                  value={userInput}
                  onFocus={() => setDropdownOpen(true)}
                  onChange={(e) => {
                    setUserInput(e.target.value);
                    setDropdownOpen(true);
                  }}
                  placeholder="輸入帳號關鍵字，或任意外部 User ID / Email"
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 py-2 pl-3 pr-8 text-sm text-white placeholder-slate-500 outline-none transition focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/20"
                />
                {userInput && (
                  <button
                    type="button"
                    aria-label="清除輸入"
                    onClick={() => {
                      setUserInput("");
                      setDropdownOpen(true);
                    }}
                    className="absolute right-2 top-1/2 -translate-y-1/2 rounded px-1.5 py-0.5 text-xs text-slate-400 transition hover:bg-slate-800 hover:text-white"
                  >
                    ×
                  </button>
                )}
              </div>

              {dropdownOpen && (
                <div className="absolute z-20 mt-1.5 max-h-64 w-full overflow-y-auto rounded-xl border border-slate-700 bg-slate-900 shadow-2xl">
                  {searchingUsers ? (
                    <div className="px-3.5 py-3 text-xs text-slate-400">搜尋使用者中...</div>
                  ) : (
                    <>
                      {suggestions.length > 0 ? (
                        <div className="py-1">
                          <p className="px-3 py-1 text-[11px] font-medium uppercase tracking-wider text-slate-500">
                            平台使用者
                          </p>
                          {suggestions.map((user) => (
                            <button
                              key={user.id}
                              type="button"
                              onClick={() => handleSelectCandidate(user.username)}
                              className="flex w-full items-center justify-between gap-2 px-3.5 py-2 text-left text-sm text-slate-200 transition hover:bg-slate-800"
                            >
                              <div className="min-w-0">
                                <div className="flex items-center gap-2">
                                  <span className="font-medium text-white">{user.username}</span>
                                  {user.id === currentUser.id && (
                                    <span className="rounded-full bg-indigo-500/15 px-1.5 py-0.5 text-[10px] text-indigo-300">
                                      目前登入
                                    </span>
                                  )}
                                </div>
                                <p className="truncate font-mono text-[11px] text-slate-500">
                                  {user.id}
                                </p>
                              </div>
                              {user.groups.length > 0 && (
                                <span className="shrink-0 text-[11px] text-slate-400">
                                  {user.groups.map((g) => g.name).join(", ")}
                                </span>
                              )}
                            </button>
                          ))}
                        </div>
                      ) : (
                        <div className="px-3.5 py-2.5 text-xs text-slate-500">
                          找不到相符的平台使用者
                        </div>
                      )}

                      {trimmedInput && !hasExactMatch && (
                        <div className="border-t border-slate-800 py-1">
                          <button
                            type="button"
                            onClick={() => handleSelectCandidate(trimmedInput)}
                            className="flex w-full items-center justify-between gap-2 px-3.5 py-2 text-left text-xs text-amber-200 transition hover:bg-slate-800"
                          >
                            <span>
                              以外部使用者查詢：
                              <strong className="ml-1 font-mono text-white">{trimmedInput}</strong>
                            </span>
                            <span className="rounded-full border border-amber-500/30 bg-amber-500/10 px-2 py-0.5 text-[10px] font-medium text-amber-300">
                              External
                            </span>
                          </button>
                        </div>
                      )}
                    </>
                  )}
                </div>
              )}
            </div>

            <button
              type="submit"
              disabled={querying || !canSubmit}
              className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white transition hover:bg-indigo-500 disabled:cursor-not-allowed disabled:opacity-60"
            >
              {querying ? "查詢中..." : "查詢權限"}
            </button>
          </div>

          {mode === "app" ? (
            <div>
              <label htmlFor="pdp-app" className="block text-xs font-medium text-slate-300">
                目標 APP
              </label>
              <select
                id="pdp-app"
                value={selectedAppId}
                onChange={(e) => setSelectedAppId(e.target.value)}
                disabled={apps.length === 0}
                className="mt-1.5 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white outline-none transition focus:border-indigo-500 disabled:opacity-50"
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
          ) : (
            <div className="grid gap-3 sm:grid-cols-4">
              <div>
                <label
                  htmlFor="pdp-data-app"
                  className="block text-xs font-medium text-slate-300"
                >
                  透過 APP（選填，計算交集）
                </label>
                <select
                  id="pdp-data-app"
                  value={selectedDataAppId}
                  onChange={(e) => setSelectedDataAppId(e.target.value)}
                  className="mt-1.5 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white outline-none focus:border-fuchsia-500"
                >
                  <option value="">（不限 APP，僅查 User）</option>
                  {apps.map((appItem) => (
                    <option key={appItem.id} value={appItem.id}>
                      {appItem.name}
                    </option>
                  ))}
                </select>
              </div>

              <div>
                <label htmlFor="pdp-source" className="block text-xs font-medium text-slate-300">
                  Source
                </label>
                <select
                  id="pdp-source"
                  value={selectedSourceId}
                  onChange={(e) => {
                    setSelectedSourceId(e.target.value);
                    setSelectedResourceId("");
                    setSelectedDocumentId("");
                  }}
                  disabled={dataSources.length === 0}
                  className="mt-1.5 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white outline-none focus:border-indigo-500 disabled:opacity-50"
                >
                  {dataSources.length === 0 ? (
                    <option value="">尚未建立任何 Source</option>
                  ) : (
                    dataSources.map((s) => (
                      <option key={s.id} value={s.id}>
                        {s.name}
                      </option>
                    ))
                  )}
                </select>
              </div>

              <div>
                <label htmlFor="pdp-resource" className="block text-xs font-medium text-slate-300">
                  Resource（選填）
                </label>
                <select
                  id="pdp-resource"
                  value={selectedResourceId}
                  onChange={(e) => {
                    setSelectedResourceId(e.target.value);
                    setSelectedDocumentId("");
                  }}
                  disabled={!currentSource || currentSource.resources.length === 0}
                  className="mt-1.5 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white outline-none focus:border-indigo-500 disabled:opacity-50"
                >
                  <option value="">（查詢整個 Source 層）</option>
                  {(currentSource?.resources ?? []).map((r) => (
                    <option key={r.id} value={r.id}>
                      {r.name}
                    </option>
                  ))}
                </select>
              </div>

              <div>
                <label htmlFor="pdp-document" className="block text-xs font-medium text-slate-300">
                  Document（選填）
                </label>
                <select
                  id="pdp-document"
                  value={selectedDocumentId}
                  onChange={(e) => setSelectedDocumentId(e.target.value)}
                  disabled={!currentResource || currentResource.documents.length === 0}
                  className="mt-1.5 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white outline-none focus:border-indigo-500 disabled:opacity-50"
                >
                  <option value="">（查詢整個 Resource 層）</option>
                  {(currentResource?.documents ?? []).map((d) => (
                    <option key={d.id} value={d.id}>
                      {d.name}
                    </option>
                  ))}
                </select>
              </div>
            </div>
          )}
        </form>

        {error && (
          <div className="mt-4 rounded-lg border border-rose-500/30 bg-rose-500/10 px-3.5 py-2.5 text-sm text-rose-200">
            {error}
          </div>
        )}
      </section>

      {/* APP result */}
      {mode === "app" ? (
        apps.length === 0 && !loadingTargets ? (
          <section className="rounded-2xl border border-slate-800 bg-slate-900/70 p-8 text-center text-sm text-slate-400">
            請先到「APP 設定」建立至少一個 APP 並設定 Action 與 Group 綁定。
          </section>
        ) : appResult ? (
          <section className="rounded-2xl border border-slate-800 bg-slate-900/70 p-6">
            <div className="flex flex-wrap items-start justify-between gap-4 border-b border-slate-800 pb-4">
              <div className="space-y-1.5">
                <div className="flex flex-wrap items-center gap-2">
                  <h3 className="text-base font-semibold text-white">
                    {appResult.user.username} → {appResult.app.name}
                  </h3>
                  {appResult.user.is_external ? (
                    <span className="rounded-full bg-amber-500/15 px-2.5 py-0.5 text-xs font-medium text-amber-300 ring-1 ring-amber-500/30">
                      外部使用者 (External)
                    </span>
                  ) : (
                    <span className="rounded-full bg-slate-800 px-2.5 py-0.5 text-xs font-medium text-slate-300">
                      平台使用者
                    </span>
                  )}
                  {appResult.is_owner && (
                    <span className="rounded-full bg-indigo-500/15 px-2.5 py-0.5 text-xs font-medium text-indigo-300 ring-1 ring-indigo-500/30">
                      APP Owner
                    </span>
                  )}
                  <span className="rounded-full bg-emerald-500/10 px-2.5 py-0.5 text-xs font-medium text-emerald-300 ring-1 ring-emerald-500/20">
                    Engine: {appResult.engine}
                  </span>
                </div>
                <p className="text-xs text-slate-400">
                  {appResult.user.is_external ? (
                    <>
                      未註冊於本平台使用者清單（SpiceDB Subject:{" "}
                      <code className="text-slate-300">{appResult.user.spicedb_subject}</code>）
                    </>
                  ) : (
                    <>
                      使用者所屬 Group：
                      {appResult.user.groups.length > 0
                        ? appResult.user.groups.map((g) => g.name).join("、")
                        : "無"}
                    </>
                  )}
                </p>
              </div>

              <div className="text-right">
                <p className="text-xs text-slate-400">有效授權 Actions</p>
                <div className="mt-1.5 flex flex-wrap justify-end gap-1.5">
                  {appResult.allowed_actions.length > 0 ? (
                    appResult.allowed_actions.map((actionName) => (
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
                  {appResult.actions.length === 0 ? (
                    <tr>
                      <td colSpan={3} className="px-4 py-8 text-center text-slate-400">
                        此 APP 尚未定義任何 Action
                      </td>
                    </tr>
                  ) : (
                    appResult.actions.map((item) => (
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
        ) : null
      ) : dataSources.length === 0 && !loadingTargets ? (
        <section className="rounded-2xl border border-slate-800 bg-slate-900/70 p-8 text-center text-sm text-slate-400">
          請先到「資料權限」建立至少一個 Source / Resource / Document 並設定授權規則。
        </section>
      ) : dataResult ? (
        <section className="rounded-2xl border border-slate-800 bg-slate-900/70 p-6">
          <div className="flex flex-wrap items-start justify-between gap-4 border-b border-slate-800 pb-4">
            <div className="space-y-1.5">
              <div className="flex flex-wrap items-center gap-2">
                <h3 className="text-base font-semibold text-white">
                  {dataResult.mode === "app_only" && dataResult.app
                    ? `APP「${dataResult.app.name}」→ ${dataResult.target.path}`
                    : dataResult.mode === "intersection" && dataResult.user && dataResult.app
                      ? `${dataResult.user.username}（透過 ${dataResult.app.name}）→ ${dataResult.target.path}`
                      : `${dataResult.user?.username ?? ""} → ${dataResult.target.path}`}
                </h3>
                {dataResult.mode === "intersection" && (
                  <span className="rounded-full bg-emerald-500/15 px-2.5 py-0.5 text-xs font-medium text-emerald-200 ring-1 ring-emerald-500/30">
                    交集 (User ∩ APP)
                  </span>
                )}
                {dataResult.mode === "app_only" && (
                  <span className="rounded-full bg-fuchsia-500/15 px-2.5 py-0.5 text-xs font-medium text-fuchsia-300 ring-1 ring-fuchsia-500/30">
                    APP Only
                  </span>
                )}
                <span className="rounded-full bg-indigo-500/15 px-2.5 py-0.5 text-xs font-medium text-indigo-300 ring-1 ring-indigo-500/30">
                  {LEVEL_LABEL[dataResult.target.target_type]}
                </span>
                {dataResult.user &&
                  (dataResult.user.is_external ? (
                    <span className="rounded-full bg-amber-500/15 px-2.5 py-0.5 text-xs font-medium text-amber-300 ring-1 ring-amber-500/30">
                      外部使用者 (External)
                    </span>
                  ) : (
                    <span className="rounded-full bg-slate-800 px-2.5 py-0.5 text-xs font-medium text-slate-300">
                      平台使用者
                    </span>
                  ))}
                <span className="rounded-full bg-emerald-500/10 px-2.5 py-0.5 text-xs font-medium text-emerald-300 ring-1 ring-emerald-500/20">
                  Engine: {dataResult.engine}
                </span>
              </div>
              <p className="text-xs text-slate-400">
                {dataResult.user === null ? (
                  <>
                    未指定使用者（APP Only 模式 · Owner：{dataResult.app?.owner_username ?? "—"}）
                  </>
                ) : dataResult.user.is_external ? (
                  <>
                    未註冊於本平台使用者清單（SpiceDB Subject:{" "}
                    <code className="text-slate-300">{dataResult.user.spicedb_subject}</code>）
                  </>
                ) : (
                  <>
                    使用者所屬 Group：
                    {dataResult.user.groups.length > 0
                      ? dataResult.user.groups.map((g) => g.name).join("、")
                      : "無"}
                  </>
                )}
              </p>
            </div>

            <div className="text-right">
              <p className="text-xs text-slate-400">有效資料 Actions</p>
              <div className="mt-1.5 flex flex-wrap justify-end gap-1.5">
                {dataResult.allowed_actions.length > 0 ? (
                  dataResult.allowed_actions.map((actionName) => (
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
                  <th className="px-4 py-3 font-medium">授權與繼承來源</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/80">
                {dataResult.actions.length === 0 ? (
                  <tr>
                    <td colSpan={3} className="px-4 py-8 text-center text-slate-400">
                      此 Source 尚未定義任何 Action
                    </td>
                  </tr>
                ) : (
                  dataResult.actions.map((item) => (
                    <tr key={item.id} className="bg-slate-950/30">
                      <td className="px-4 py-3 font-mono text-xs font-semibold text-white">
                        {item.name}
                      </td>
                      <td className="px-4 py-3">
                        <div className="flex flex-wrap items-center gap-1.5">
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
                          {dataResult.intersection_mode && (
                            <span className="text-[11px] text-slate-400">
                              User {item.user_allowed ? "✓" : "✗"} / APP{" "}
                              {item.app_allowed ? "✓" : "✗"}
                            </span>
                          )}
                        </div>
                      </td>
                      <td className="px-4 py-3">
                        {item.sources.length > 0 || (item.app_sources?.length ?? 0) > 0 ? (
                          <div className="flex flex-wrap gap-1.5">
                            {[...item.sources, ...(item.app_sources ?? [])].map((src, idx) => (
                              <span
                                key={`${src.target_id}-${src.subject_type}-${src.subject_label}-${idx}`}
                                className={`rounded-full border px-2.5 py-0.5 text-xs font-medium ${
                                  src.subject_type === "public"
                                    ? "border-sky-500/40 bg-sky-500/15 text-sky-200"
                                    : src.subject_type === "group"
                                      ? "border-indigo-500/30 bg-indigo-500/10 text-indigo-200"
                                      : src.subject_type === "app"
                                        ? "border-fuchsia-500/30 bg-fuchsia-500/10 text-fuchsia-200"
                                        : "border-emerald-500/30 bg-emerald-500/10 text-emerald-200"
                                }`}
                              >
                                {LEVEL_LABEL[src.target_type]}: {src.target_name} ·{" "}
                                {src.subject_type === "public"
                                  ? src.subject_label
                                  : src.subject_type === "group"
                                    ? `Group ${src.subject_label}`
                                    : src.subject_type === "app"
                                      ? `APP ${src.subject_label}`
                                      : `User ${src.subject_label}`}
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
