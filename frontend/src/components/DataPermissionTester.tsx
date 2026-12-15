import { type FormEvent, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { DataObjectPermissionTester } from "@/components/DataObjectPermissionTester";
import {
  ApiError,
  fetchAppDataInventory,
  fetchUserDataInventory,
  listApps,
  listDataSources,
  listUsers,
  type AppDataInventoryResponse,
  type AppItem,
  type DataActionDecision,
  type DataSourceItem,
  type DataTargetType,
  type User,
  type UserDataInventoryResponse,
  type UserDataSourcePermissions,
} from "@/lib/api";

interface DataPermissionTesterProps {
  token: string;
  currentUser: User;
  onUnauthorized: () => void;
}

type TesterSubjectMode = "combined" | "user" | "app";
type TesterViewMode = "list" | "object";

const LEVEL_LABEL: Record<DataTargetType, string> = {
  source: "Source",
  resource: "Resource",
  document: "Document",
};

function ActionPermissionsRow({
  badge,
  badgeClass,
  name,
  allowedActions,
  actions,
  intersectionMode,
  showBlockedBreakdown,
}: {
  badge: string;
  badgeClass: string;
  name: string;
  allowedActions: string[];
  actions: DataActionDecision[];
  intersectionMode: boolean;
  showBlockedBreakdown: boolean;
}) {
  const allowedDecisions = actions.filter((a) => a.allowed);
  const partialBlocked = intersectionMode
    ? actions.filter((a) => !a.allowed && (a.user_allowed || a.app_allowed))
    : [];

  return (
    <div className="flex flex-wrap items-start justify-between gap-3 py-2">
      <div className="flex items-center gap-2">
        <span className={`rounded border px-1.5 py-0.5 text-[10px] font-semibold ${badgeClass}`}>
          {badge}
        </span>
        <span className="text-sm font-medium text-white">{name}</span>
      </div>

      <div className="flex flex-1 flex-wrap items-center justify-end gap-1.5">
        {allowedActions.length === 0 && (!showBlockedBreakdown || partialBlocked.length === 0) ? (
          <span className="rounded-md border border-slate-800 bg-slate-900 px-2 py-0.5 text-[11px] text-slate-500">
            無權限
          </span>
        ) : (
          <>
            {allowedDecisions.map((decision) => {
              const allSources = [...decision.sources, ...(decision.app_sources ?? [])];
              return (
                <div
                  key={decision.id}
                  className="inline-flex flex-wrap items-center gap-1 rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-2 py-0.5"
                >
                  <span className="font-mono text-xs font-semibold text-emerald-200">
                    {decision.name}
                  </span>
                  {allSources.map((src, idx) => (
                    <span
                      key={`${src.target_id}-${src.subject_type}-${src.subject_label}-${idx}`}
                      className={`rounded-full px-1.5 py-0.5 text-[10px] ${
                        src.subject_type === "public"
                          ? "bg-sky-500/20 text-sky-200"
                          : src.subject_type === "group"
                            ? "bg-indigo-500/20 text-indigo-200"
                            : src.subject_type === "app"
                              ? "bg-fuchsia-500/20 text-fuchsia-200"
                              : "bg-emerald-500/20 text-emerald-100"
                      }`}
                    >
                      {LEVEL_LABEL[src.target_type]}: {src.target_name} ·{" "}
                      {src.subject_type === "public"
                        ? "user:*"
                        : src.subject_type === "group"
                          ? `Group ${src.subject_label}`
                          : src.subject_type === "app"
                            ? `APP ${src.subject_label}`
                            : `User ${src.subject_label}`}
                    </span>
                  ))}
                </div>
              );
            })}

            {showBlockedBreakdown &&
              partialBlocked.map((decision) => (
                <div
                  key={`blocked-${decision.id}`}
                  title="交集未通過：僅單方有權限"
                  className="inline-flex items-center gap-1 rounded-lg border border-amber-500/30 bg-amber-500/10 px-2 py-0.5 text-[11px] text-amber-200"
                >
                  <span className="font-mono font-semibold line-through opacity-80">
                    {decision.name}
                  </span>
                  <span className="text-[10px] text-amber-300/90">
                    {decision.user_allowed ? "User ✓ / APP ✗" : "User ✗ / APP ✓"}
                  </span>
                </div>
              ))}
          </>
        )}
      </div>
    </div>
  );
}

function filterAccessibleSources(
  sources: UserDataSourcePermissions[],
  onlyAccessible: boolean,
): UserDataSourcePermissions[] {
  if (!onlyAccessible) {
    return sources;
  }
  return sources
    .map((src) => {
      const filteredResources = src.resources
        .map((res) => {
          const filteredDocs = res.documents.filter((doc) => doc.allowed_actions.length > 0);
          const keepRes = res.allowed_actions.length > 0 || filteredDocs.length > 0;
          return keepRes ? { ...res, documents: filteredDocs } : null;
        })
        .filter((r): r is NonNullable<typeof r> => r !== null);

      const keepSrc = src.allowed_actions.length > 0 || filteredResources.length > 0;
      return keepSrc ? { ...src, resources: filteredResources } : null;
    })
    .filter((s): s is NonNullable<typeof s> => s !== null);
}

export function DataPermissionTester({
  token,
  currentUser,
  onUnauthorized,
}: DataPermissionTesterProps) {
  const [viewMode, setViewMode] = useState<TesterViewMode>("list");
  const [subjectMode, setSubjectMode] = useState<TesterSubjectMode>("combined");

  const [sourceOptions, setSourceOptions] = useState<DataSourceItem[]>([]);
  const [appOptions, setAppOptions] = useState<AppItem[]>([]);
  const [selectedAppId, setSelectedAppId] = useState("");
  const [selectedSourceId, setSelectedSourceId] = useState("");
  const [selectedAction, setSelectedAction] = useState("");
  const [onlyAccessible, setOnlyAccessible] = useState(true);
  const [showBlockedBreakdown, setShowBlockedBreakdown] = useState(true);

  const [userInput, setUserInput] = useState(currentUser.username);
  const [activeQueryUser, setActiveQueryUser] = useState(currentUser.username);
  const [suggestions, setSuggestions] = useState<User[]>([]);
  const [searchingUsers, setSearchingUsers] = useState(false);
  const [dropdownOpen, setDropdownOpen] = useState(false);
  const comboboxRef = useRef<HTMLDivElement | null>(null);

  const [userResult, setUserResult] = useState<UserDataInventoryResponse | null>(null);
  const [appResult, setAppResult] = useState<AppDataInventoryResponse | null>(null);
  const [querying, setQuerying] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    void Promise.all([listDataSources(token), listApps(token)])
      .then(([sourcesData, appsData]) => {
        if (!active) {
          return;
        }
        setSourceOptions(sourcesData);
        setAppOptions(appsData);
        setSelectedAppId((prev) =>
          appsData.some((a) => a.id === prev) ? prev : (appsData[0]?.id ?? ""),
        );
      })
      .catch((err) => {
        if (active && err instanceof ApiError && err.status === 401) {
          onUnauthorized();
        }
      });
    return () => {
      active = false;
    };
  }, [token, onUnauthorized]);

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
    if (!dropdownOpen || subjectMode === "app") {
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
  }, [dropdownOpen, subjectMode, userInput, token, onUnauthorized]);

  const availableActionNames = useMemo(() => {
    const names = new Set<string>();
    const targetSources = selectedSourceId
      ? sourceOptions.filter((s) => s.id === selectedSourceId)
      : sourceOptions;
    for (const src of targetSources) {
      for (const act of src.actions) {
        names.add(act.name);
      }
    }
    return Array.from(names).sort();
  }, [sourceOptions, selectedSourceId]);

  const runUserOrCombinedQuery = useCallback(
    async (userIdentifier: string, appId?: string) => {
      const cleaned = userIdentifier.trim();
      if (!cleaned && !appId) {
        setUserResult(null);
        return;
      }
      setQuerying(true);
      setError(null);
      try {
        const data = await fetchUserDataInventory(token, cleaned || undefined, {
          appId: appId || undefined,
          sourceId: selectedSourceId || undefined,
          action: selectedAction || undefined,
        });
        setUserResult(data);
      } catch (err) {
        if (err instanceof ApiError && err.status === 401) {
          onUnauthorized();
          return;
        }
        setUserResult(null);
        setError(err instanceof Error ? err.message : "查詢資料權限失敗");
      } finally {
        setQuerying(false);
      }
    },
    [token, selectedSourceId, selectedAction, onUnauthorized],
  );

  const runAppQuery = useCallback(
    async (appId: string) => {
      if (!appId) {
        setAppResult(null);
        return;
      }
      setQuerying(true);
      setError(null);
      try {
        const data = await fetchAppDataInventory(token, appId, {
          sourceId: selectedSourceId || undefined,
          action: selectedAction || undefined,
        });
        setAppResult(data);
      } catch (err) {
        if (err instanceof ApiError && err.status === 401) {
          onUnauthorized();
          return;
        }
        setAppResult(null);
        setError(err instanceof Error ? err.message : "查詢 APP 資料權限失敗");
      } finally {
        setQuerying(false);
      }
    },
    [token, selectedSourceId, selectedAction, onUnauthorized],
  );

  useEffect(() => {
    if (subjectMode === "combined") {
      if (selectedAppId) {
        void runUserOrCombinedQuery(activeQueryUser, selectedAppId);
      } else {
        setUserResult(null);
      }
    } else if (subjectMode === "user") {
      if (activeQueryUser.trim()) {
        void runUserOrCombinedQuery(activeQueryUser, undefined);
      }
    } else if (selectedAppId) {
      void runAppQuery(selectedAppId);
    }
  }, [subjectMode, activeQueryUser, selectedAppId, runUserOrCombinedQuery, runAppQuery]);

  const handleSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (subjectMode === "combined") {
      const cleaned = userInput.trim();
      if (!selectedAppId) {
        return;
      }
      setDropdownOpen(false);
      setActiveQueryUser(cleaned);
      void runUserOrCombinedQuery(cleaned, selectedAppId);
    } else if (subjectMode === "user") {
      const cleaned = userInput.trim();
      if (!cleaned) {
        return;
      }
      setDropdownOpen(false);
      setActiveQueryUser(cleaned);
      void runUserOrCombinedQuery(cleaned, undefined);
    } else if (selectedAppId) {
      void runAppQuery(selectedAppId);
    }
  };

  const handleSelectCandidate = (identifier: string) => {
    setUserInput(identifier);
    setActiveQueryUser(identifier);
    setDropdownOpen(false);
  };

  const activeInventory = subjectMode === "app" ? appResult : userResult;
  const visibleSources = useMemo(
    () => (activeInventory ? filterAccessibleSources(activeInventory.sources, onlyAccessible) : []),
    [activeInventory, onlyAccessible],
  );

  const trimmedInput = userInput.trim();
  const hasExactMatch = suggestions.some(
    (u) => u.username.toLowerCase() === trimmedInput.toLowerCase() || u.id === trimmedInput,
  );
  const isIntersection =
    subjectMode === "combined" && Boolean(userResult?.intersection_mode);

  const canSubmit =
    subjectMode === "combined"
      ? Boolean(selectedAppId)
      : subjectMode === "user"
        ? Boolean(trimmedInput)
        : Boolean(selectedAppId);

  return (
    <div className="space-y-6">
      {/* Sub-navigation: List API vs Single Object Permission / Check API */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-800 bg-slate-900/60 px-4 py-3">
        <div className="inline-flex rounded-lg border border-slate-800 bg-slate-950 p-1">
          <button
            type="button"
            onClick={() => setViewMode("list")}
            className={`rounded-md px-3.5 py-1.5 text-xs font-medium transition ${
              viewMode === "list"
                ? "bg-indigo-600 text-white"
                : "text-slate-400 hover:text-slate-200"
            }`}
          >
            權限清單測試（List API）
          </button>
          <button
            type="button"
            onClick={() => setViewMode("object")}
            className={`rounded-md px-3.5 py-1.5 text-xs font-medium transition ${
              viewMode === "object"
                ? "bg-indigo-600 text-white"
                : "text-slate-400 hover:text-slate-200"
            }`}
          >
            單一 Object 權限測試（Permissions / Check API）
          </button>
        </div>

        <p className="text-xs text-slate-400">
          {viewMode === "list"
            ? "盤點主體可存取的所有資料資產"
            : "查詢對指定 Object 可執行的所有 Actions 與 Check API 判定"}
        </p>
      </div>

      {viewMode === "object" ? (
        <DataObjectPermissionTester
          token={token}
          currentUser={currentUser}
          sourceOptions={sourceOptions}
          appOptions={appOptions}
          onUnauthorized={onUnauthorized}
        />
      ) : (
        <>
          <section className="rounded-2xl border border-slate-800 bg-slate-900/70 p-6">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-base font-semibold text-white">資料權限綜合測試</h2>
            <p className="mt-1 text-xs text-slate-400">
              模擬真實場景：計算 <strong className="text-slate-200">User 透過指定 APP</strong>{" "}
              時的最終交集權限（<code className="text-slate-300">User ∩ APP</code>），也可單獨檢查 User 或 APP
            </p>
          </div>

          <div className="inline-flex rounded-lg border border-slate-800 bg-slate-950 p-1">
            <button
              type="button"
              onClick={() => setSubjectMode("combined")}
              className={`rounded-md px-3 py-1 text-xs font-medium transition ${
                subjectMode === "combined"
                  ? "bg-emerald-600 text-white"
                  : "text-slate-400 hover:text-slate-200"
              }`}
            >
              綜合測試 (User ∩ APP)
            </button>
            <button
              type="button"
              onClick={() => setSubjectMode("user")}
              className={`rounded-md px-3 py-1 text-xs font-medium transition ${
                subjectMode === "user"
                  ? "bg-indigo-600 text-white"
                  : "text-slate-400 hover:text-slate-200"
              }`}
            >
              僅查 User
            </button>
            <button
              type="button"
              onClick={() => setSubjectMode("app")}
              className={`rounded-md px-3 py-1 text-xs font-medium transition ${
                subjectMode === "app"
                  ? "bg-fuchsia-600 text-white"
                  : "text-slate-400 hover:text-slate-200"
              }`}
            >
              僅查 APP
            </button>
          </div>
        </div>

        <form onSubmit={handleSubmit} className="space-y-3">
          <div className="grid gap-3 sm:grid-cols-[1.3fr_1fr_auto] sm:items-end">
            {subjectMode !== "app" && (
              <div ref={comboboxRef} className="relative">
                <label
                  htmlFor="data-tester-user"
                  className="block text-xs font-medium text-slate-300"
                >
                  {subjectMode === "combined"
                    ? "使用者（選填；留空即為 APP Only 模式）"
                    : "使用者（模糊搜尋或輸入外部 User）"}
                </label>
                <div className="relative mt-1.5">
                  <input
                    id="data-tester-user"
                    type="text"
                    autoComplete="off"
                    value={userInput}
                    onFocus={() => setDropdownOpen(true)}
                    onChange={(e) => {
                      setUserInput(e.target.value);
                      setDropdownOpen(true);
                    }}
                    placeholder="輸入帳號關鍵字，或外部 User（如 partner@external.io）"
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 py-2 pl-3 pr-8 text-sm text-white placeholder-slate-500 outline-none transition focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/20"
                  />
                  {userInput && (
                    <button
                      type="button"
                      aria-label="清除輸入"
                      onClick={() => {
                        setUserInput("");
                        if (subjectMode === "combined") {
                          setActiveQueryUser("");
                        }
                        setDropdownOpen(true);
                      }}
                      className="absolute right-2 top-1/2 -translate-y-1/2 rounded px-1.5 py-0.5 text-xs text-slate-400 hover:bg-slate-800 hover:text-white"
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
                                  <span className="font-medium text-white">{user.username}</span>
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
                                以外部使用者測試：
                                <strong className="ml-1 font-mono text-white">
                                  {trimmedInput}
                                </strong>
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
            )}

            {subjectMode !== "user" && (
              <div>
                <label
                  htmlFor="data-tester-app"
                  className="block text-xs font-medium text-slate-300"
                >
                  {subjectMode === "combined" ? "透過哪個 APP 存取" : "目標 APP"}
                </label>
                <select
                  id="data-tester-app"
                  value={selectedAppId}
                  onChange={(e) => setSelectedAppId(e.target.value)}
                  disabled={appOptions.length === 0}
                  className="mt-1.5 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white outline-none focus:border-fuchsia-500 disabled:opacity-50"
                >
                  {appOptions.length === 0 ? (
                    <option value="">尚未建立任何 APP</option>
                  ) : (
                    appOptions.map((appItem) => (
                      <option key={appItem.id} value={appItem.id}>
                        {appItem.name}（Owner: {appItem.owner_username}）
                      </option>
                    ))
                  )}
                </select>
              </div>
            )}

            <button
              type="submit"
              disabled={querying || !canSubmit}
              className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white transition hover:bg-indigo-500 disabled:cursor-not-allowed disabled:opacity-60"
            >
              {querying ? "查詢中..." : "執行測試"}
            </button>
          </div>

          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label
                htmlFor="data-tester-source"
                className="block text-xs font-medium text-slate-300"
              >
                篩選 Source
              </label>
              <select
                id="data-tester-source"
                value={selectedSourceId}
                onChange={(e) => {
                  setSelectedSourceId(e.target.value);
                  setSelectedAction("");
                }}
                className="mt-1.5 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white outline-none focus:border-indigo-500"
              >
                <option value="">全部 Source</option>
                {sourceOptions.map((src) => (
                  <option key={src.id} value={src.id}>
                    {src.name}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label
                htmlFor="data-tester-action"
                className="block text-xs font-medium text-slate-300"
              >
                篩選 Action
              </label>
              <select
                id="data-tester-action"
                value={selectedAction}
                onChange={(e) => setSelectedAction(e.target.value)}
                className="mt-1.5 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white outline-none focus:border-indigo-500"
              >
                <option value="">全部 Action</option>
                {availableActionNames.map((name) => (
                  <option key={name} value={name}>
                    {name}
                  </option>
                ))}
              </select>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-5 pt-1 text-xs text-slate-300">
            <label className="inline-flex cursor-pointer items-center gap-2">
              <input
                type="checkbox"
                checked={onlyAccessible}
                onChange={(e) => setOnlyAccessible(e.target.checked)}
                className="h-3.5 w-3.5 rounded border-slate-600 bg-slate-950 accent-indigo-500"
              />
              僅顯示最終有權限的資料資產
            </label>
            {isIntersection && (
              <label className="inline-flex cursor-pointer items-center gap-2">
                <input
                  type="checkbox"
                  checked={showBlockedBreakdown}
                  onChange={(e) => setShowBlockedBreakdown(e.target.checked)}
                  className="h-3.5 w-3.5 rounded border-slate-600 bg-slate-950 accent-amber-500"
                />
                顯示被交集排除的單方權限（User ✓/APP ✗ 或 User ✗/APP ✓）
              </label>
            )}
          </div>
        </form>

        {error && (
          <div className="mt-4 rounded-lg border border-rose-500/30 bg-rose-500/10 px-3.5 py-2.5 text-sm text-rose-200">
            {error}
          </div>
        )}
      </section>

      {isIntersection && appOptions.length === 0 ? (
        <section className="rounded-2xl border border-slate-800 bg-slate-900/70 p-8 text-center text-sm text-slate-400">
          請先至「APP 設定」建立至少一個 APP 並綁定資料權限。
        </section>
      ) : activeInventory ? (
        <section className="rounded-2xl border border-slate-800 bg-slate-900/70 p-6">
          <div className="flex flex-wrap items-start justify-between gap-4 border-b border-slate-800 pb-4">
            <div className="space-y-1.5">
              {subjectMode !== "app" && userResult ? (
                <>
                  <div className="flex flex-wrap items-center gap-2">
                    <h3 className="text-base font-semibold text-white">
                      {userResult.mode === "app_only" && userResult.app
                        ? `APP「${userResult.app.name}」的資料權限（APP Only）`
                        : userResult.mode === "intersection" && userResult.user && userResult.app
                          ? `${userResult.user.username} 透過 APP「${userResult.app.name}」的最終資料權限`
                          : `${userResult.user?.username ?? ""} 的資料權限總覽`}
                    </h3>
                    {userResult.mode === "intersection" && (
                      <span className="rounded-full bg-emerald-500/15 px-2.5 py-0.5 text-xs font-medium text-emerald-200 ring-1 ring-emerald-500/30">
                        交集模式 (User ∩ APP)
                      </span>
                    )}
                    {userResult.mode === "app_only" && (
                      <span className="rounded-full bg-fuchsia-500/15 px-2.5 py-0.5 text-xs font-medium text-fuchsia-300 ring-1 ring-fuchsia-500/30">
                        APP Only
                      </span>
                    )}
                    {userResult.user &&
                      (userResult.user.is_external ? (
                        <span className="rounded-full bg-amber-500/15 px-2.5 py-0.5 text-xs font-medium text-amber-300 ring-1 ring-amber-500/30">
                          外部使用者 (External)
                        </span>
                      ) : (
                        <span className="rounded-full bg-slate-800 px-2.5 py-0.5 text-xs font-medium text-slate-300">
                          平台使用者
                        </span>
                      ))}
                    <span className="rounded-full bg-emerald-500/10 px-2.5 py-0.5 text-xs font-medium text-emerald-300 ring-1 ring-emerald-500/20">
                      Engine: {userResult.engine}
                    </span>
                  </div>
                  <p className="text-xs text-slate-400">
                    {userResult.user === null ? (
                      <>未指定使用者（APP Only 模式）</>
                    ) : userResult.user.is_external ? (
                      <>
                        User Subject：
                        <code className="text-slate-300">{userResult.user.spicedb_subject}</code>
                      </>
                    ) : (
                      <>
                        所屬 Group：
                        {userResult.user.groups.length > 0
                          ? userResult.user.groups.map((g) => g.name).join("、")
                          : "無"}
                      </>
                    )}
                    {userResult.app && (
                      <>
                        {" "}
                        · APP Owner：
                        <span className="text-slate-300">{userResult.app.owner_username}</span>
                      </>
                    )}
                  </p>
                </>
              ) : appResult ? (
                <>
                  <div className="flex flex-wrap items-center gap-2">
                    <h3 className="text-base font-semibold text-white">
                      APP「{appResult.app.name}」的資料權限總覽
                    </h3>
                    <span className="rounded-full bg-fuchsia-500/15 px-2.5 py-0.5 text-xs font-medium text-fuchsia-300 ring-1 ring-fuchsia-500/30">
                      APP
                    </span>
                    <span className="rounded-full bg-emerald-500/10 px-2.5 py-0.5 text-xs font-medium text-emerald-300 ring-1 ring-emerald-500/20">
                      Engine: {appResult.engine}
                    </span>
                  </div>
                  <p className="text-xs text-slate-400">
                    Owner：{appResult.app.owner_username} · SpiceDB Subject：
                    <code className="text-slate-300">{appResult.spicedb_subject}</code>
                  </p>
                </>
              ) : null}
            </div>

            <div className="grid grid-cols-3 gap-2 text-center">
              <div className="rounded-lg border border-slate-800 bg-slate-950/60 px-3 py-1.5">
                <p className="text-[10px] uppercase tracking-wider text-slate-400">Sources</p>
                <p className="text-sm font-semibold text-white">
                  {activeInventory.summary.accessible_sources}
                  <span className="text-xs font-normal text-slate-500">
                    /{activeInventory.summary.total_sources}
                  </span>
                </p>
              </div>
              <div className="rounded-lg border border-slate-800 bg-slate-950/60 px-3 py-1.5">
                <p className="text-[10px] uppercase tracking-wider text-slate-400">Resources</p>
                <p className="text-sm font-semibold text-white">
                  {activeInventory.summary.accessible_resources}
                  <span className="text-xs font-normal text-slate-500">
                    /{activeInventory.summary.total_resources}
                  </span>
                </p>
              </div>
              <div className="rounded-lg border border-slate-800 bg-slate-950/60 px-3 py-1.5">
                <p className="text-[10px] uppercase tracking-wider text-slate-400">Documents</p>
                <p className="text-sm font-semibold text-white">
                  {activeInventory.summary.accessible_documents}
                  <span className="text-xs font-normal text-slate-500">
                    /{activeInventory.summary.total_documents}
                  </span>
                </p>
              </div>
            </div>
          </div>

          <div className="mt-5 space-y-4">
            {activeInventory.summary.total_sources === 0 ? (
              <div className="rounded-xl border border-slate-800 bg-slate-950/30 py-8 text-center text-sm text-slate-400">
                系統尚未建立任何 Source，請先至「資料權限」建立資料階層。
              </div>
            ) : visibleSources.length === 0 ? (
              <div className="rounded-xl border border-slate-800 bg-slate-950/30 py-8 text-center text-sm text-slate-400">
                <p>
                  {isIntersection
                    ? "此使用者與 APP 的交集結果沒有任何允許的資料權限。"
                    : `此${subjectMode === "user" ? "使用者" : " APP "}在目前篩選條件下沒有任何資料權限。`}
                </p>
                {onlyAccessible && (
                  <button
                    type="button"
                    onClick={() => setOnlyAccessible(false)}
                    className="mt-2 text-xs text-indigo-400 underline hover:text-indigo-300"
                  >
                    顯示全部資料資產以檢視 User 與 APP 各自的權限落差
                  </button>
                )}
              </div>
            ) : (
              visibleSources.map((src) => (
                <div
                  key={src.id}
                  className="rounded-xl border border-slate-800 bg-slate-950/40 px-4 py-3"
                >
                  <ActionPermissionsRow
                    badge="SRC"
                    badgeClass="border-indigo-500/40 bg-indigo-500/15 text-indigo-300"
                    name={src.name}
                    allowedActions={src.allowed_actions}
                    actions={src.actions}
                    intersectionMode={isIntersection}
                    showBlockedBreakdown={showBlockedBreakdown}
                  />

                  {src.resources.length > 0 && (
                    <div className="mt-2 space-y-2 border-l border-slate-800 pl-4 ml-2">
                      {src.resources.map((res) => (
                        <div key={res.id} className="border-t border-slate-800/60 pt-1">
                          <ActionPermissionsRow
                            badge="RES"
                            badgeClass="border-sky-500/40 bg-sky-500/15 text-sky-300"
                            name={res.name}
                            allowedActions={res.allowed_actions}
                            actions={res.actions}
                            intersectionMode={isIntersection}
                            showBlockedBreakdown={showBlockedBreakdown}
                          />

                          {res.documents.length > 0 && (
                            <div className="mt-1 space-y-1 border-l border-slate-800 pl-4 ml-2">
                              {res.documents.map((doc) => (
                                <div key={doc.id} className="border-t border-slate-800/50 pt-0.5">
                                  <ActionPermissionsRow
                                    badge="DOC"
                                    badgeClass="border-amber-500/40 bg-amber-500/15 text-amber-300"
                                    name={doc.name}
                                    allowedActions={doc.allowed_actions}
                                    actions={doc.actions}
                                    intersectionMode={isIntersection}
                                    showBlockedBreakdown={showBlockedBreakdown}
                                  />
                                </div>
                              ))}
                            </div>
                          )}
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              ))
            )}
          </div>
        </section>
      ) : null}
        </>
      )}
    </div>
  );
}
