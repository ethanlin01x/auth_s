import { type FormEvent, useCallback, useEffect, useRef, useState } from "react";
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
  const [apps, setApps] = useState<AppItem[]>([]);
  const [selectedAppId, setSelectedAppId] = useState("");
  const [loadingApps, setLoadingApps] = useState(true);

  const [userInput, setUserInput] = useState(currentUser.username);
  const [activeQueryUser, setActiveQueryUser] = useState(currentUser.username);
  const [suggestions, setSuggestions] = useState<User[]>([]);
  const [searchingUsers, setSearchingUsers] = useState(false);
  const [dropdownOpen, setDropdownOpen] = useState(false);
  const comboboxRef = useRef<HTMLDivElement | null>(null);

  const [result, setResult] = useState<UserAppPermissionsResponse | null>(null);
  const [querying, setQuerying] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadApps = useCallback(async () => {
    setLoadingApps(true);
    setError(null);
    try {
      const appsData = await listApps(token);
      setApps(appsData);
      setSelectedAppId((prev) =>
        appsData.some((a) => a.id === prev) ? prev : (appsData[0]?.id ?? ""),
      );
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        onUnauthorized();
        return;
      }
      setError(err instanceof Error ? err.message : "無法載入 APP 清單");
    } finally {
      setLoadingApps(false);
    }
  }, [token, onUnauthorized]);

  useEffect(() => {
    void loadApps();
  }, [loadApps]);

  // Close suggestion dropdown when clicking outside
  useEffect(() => {
    const handleClickOutside = (event: MouseEvent) => {
      if (comboboxRef.current && !comboboxRef.current.contains(event.target as Node)) {
        setDropdownOpen(false);
      }
    };
    document.addEventListener("mousedown", handleClickOutside);
    return () => document.removeEventListener("mousedown", handleClickOutside);
  }, []);

  // Debounced server-side fuzzy search for users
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

  const runQuery = useCallback(
    async (userIdentifier: string, appId: string) => {
      const cleaned = userIdentifier.trim();
      if (!cleaned || !appId) {
        setResult(null);
        return;
      }
      setQuerying(true);
      setError(null);
      try {
        const data = await fetchUserAppPermissions(token, cleaned, appId);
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
    if (!loadingApps && activeQueryUser.trim() && selectedAppId) {
      void runQuery(activeQueryUser, selectedAppId);
    }
  }, [loadingApps, activeQueryUser, selectedAppId, runQuery]);

  const handleSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const cleaned = userInput.trim();
    if (!cleaned || !selectedAppId) {
      return;
    }
    setDropdownOpen(false);
    setActiveQueryUser(cleaned);
    void runQuery(cleaned, selectedAppId);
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

  return (
    <div className="space-y-6">
      <section className="rounded-2xl border border-slate-800 bg-slate-900/70 p-6">
        <div className="mb-4">
          <h2 className="text-base font-semibold text-white">PDP 權限查詢</h2>
          <p className="mt-1 text-xs text-slate-400">
            支援模糊搜尋平台使用者，或直接輸入外部 User 識別碼（例如{" "}
            <code className="text-slate-300">partner@external.io</code>）即時透過 SpiceDB 查詢權限
          </p>
        </div>

        <form
          onSubmit={handleSubmit}
          className="grid gap-3 sm:grid-cols-[1.3fr_1fr_auto] sm:items-end"
        >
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
            type="submit"
            disabled={querying || !trimmedInput || !selectedAppId}
            className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white transition hover:bg-indigo-500 disabled:cursor-not-allowed disabled:opacity-60"
          >
            {querying ? "查詢中..." : "查詢權限"}
          </button>
        </form>

        {error && (
          <div className="mt-4 rounded-lg border border-rose-500/30 bg-rose-500/10 px-3.5 py-2.5 text-sm text-rose-200">
            {error}
          </div>
        )}
      </section>

      {apps.length === 0 && !loadingApps ? (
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
                {result.user.is_external ? (
                  <span className="rounded-full bg-amber-500/15 px-2.5 py-0.5 text-xs font-medium text-amber-300 ring-1 ring-amber-500/30">
                    外部使用者 (External)
                  </span>
                ) : (
                  <span className="rounded-full bg-slate-800 px-2.5 py-0.5 text-xs font-medium text-slate-300">
                    平台使用者
                  </span>
                )}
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
                {result.user.is_external ? (
                  <>
                    未註冊於本平台使用者清單（SpiceDB Subject:{" "}
                    <code className="text-slate-300">{result.user.spicedb_subject}</code>）
                  </>
                ) : (
                  <>
                    使用者所屬 Group：
                    {result.user.groups.length > 0
                      ? result.user.groups.map((g) => g.name).join("、")
                      : "無"}
                  </>
                )}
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
