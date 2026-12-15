import { type FormEvent, useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  ApiError,
  checkDataPermission,
  fetchUserDataPermissions,
  listUsers,
  type AppItem,
  type DataPermissionCheckResponse,
  type DataSourceItem,
  type DataTargetType,
  type User,
  type UserDataPermissionsResponse,
} from "@/lib/api";

interface DataObjectPermissionTesterProps {
  token: string;
  currentUser: User;
  sourceOptions: DataSourceItem[];
  appOptions: AppItem[];
  onUnauthorized: () => void;
}

const LEVEL_LABEL: Record<DataTargetType, string> = {
  source: "Source",
  resource: "Resource",
  document: "Document",
};

export function DataObjectPermissionTester({
  token,
  currentUser,
  sourceOptions,
  appOptions,
  onUnauthorized,
}: DataObjectPermissionTesterProps) {
  const [selectedSourceId, setSelectedSourceId] = useState(() => sourceOptions[0]?.id ?? "");
  const [selectedResourceId, setSelectedResourceId] = useState("");
  const [selectedDocumentId, setSelectedDocumentId] = useState("");

  const [userInput, setUserInput] = useState(currentUser.username);
  const [activeQueryUser, setActiveQueryUser] = useState(currentUser.username);
  const [selectedAppId, setSelectedAppId] = useState(() => appOptions[0]?.id ?? "");

  const [suggestions, setSuggestions] = useState<User[]>([]);
  const [searchingUsers, setSearchingUsers] = useState(false);
  const [dropdownOpen, setDropdownOpen] = useState(false);
  const comboboxRef = useRef<HTMLDivElement | null>(null);

  const [objectResult, setObjectResult] = useState<UserDataPermissionsResponse | null>(null);
  const [querying, setQuerying] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [checkActionInput, setCheckActionInput] = useState("select");
  const [checkResult, setCheckResult] = useState<DataPermissionCheckResponse | null>(null);
  const [checkingAction, setCheckingAction] = useState(false);
  const [checkError, setCheckError] = useState<string | null>(null);

  useEffect(() => {
    setSelectedSourceId((prev) =>
      sourceOptions.some((s) => s.id === prev) ? prev : (sourceOptions[0]?.id ?? ""),
    );
  }, [sourceOptions]);

  useEffect(() => {
    setSelectedAppId((prev) => {
      if (prev && appOptions.some((a) => a.id === prev)) {
        return prev;
      }
      return prev === "" ? "" : (appOptions[0]?.id ?? "");
    });
  }, [appOptions]);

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
    () => sourceOptions.find((s) => s.id === selectedSourceId) ?? null,
    [sourceOptions, selectedSourceId],
  );
  const currentResource = useMemo(
    () => currentSource?.resources.find((r) => r.id === selectedResourceId) ?? null,
    [currentSource, selectedResourceId],
  );

  const activeTarget = useMemo<{ type: DataTargetType; id: string } | null>(() => {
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

  useEffect(() => {
    const firstAction = currentSource?.actions[0]?.name;
    if (firstAction) {
      setCheckActionInput((prev) => prev || firstAction);
    }
  }, [currentSource]);

  const runObjectQuery = useCallback(
    async (userIdentifier: string) => {
      const cleanedUser = userIdentifier.trim();
      if (!activeTarget || (!cleanedUser && !selectedAppId)) {
        setObjectResult(null);
        return;
      }
      setQuerying(true);
      setError(null);
      try {
        const data = await fetchUserDataPermissions(
          token,
          cleanedUser || undefined,
          activeTarget.type,
          activeTarget.id,
          selectedAppId || undefined,
        );
        setObjectResult(data);
      } catch (err) {
        if (err instanceof ApiError && err.status === 401) {
          onUnauthorized();
          return;
        }
        setObjectResult(null);
        setError(err instanceof Error ? err.message : "Failed to query Object permissions");
      } finally {
        setQuerying(false);
      }
    },
    [activeTarget, selectedAppId, token, onUnauthorized],
  );

  useEffect(() => {
    setCheckResult(null);
    setCheckError(null);
    if (activeTarget && (activeQueryUser.trim() || selectedAppId)) {
      void runObjectQuery(activeQueryUser);
    } else {
      setObjectResult(null);
    }
  }, [activeTarget, activeQueryUser, selectedAppId, runObjectQuery]);

  const handleSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const cleaned = userInput.trim();
    if (!activeTarget || (!cleaned && !selectedAppId)) {
      return;
    }
    setDropdownOpen(false);
    setActiveQueryUser(cleaned);
    void runObjectQuery(cleaned);
  };

  const handleRunCheckApi = async (actionOverride?: string) => {
    const actionToCheck = (actionOverride ?? checkActionInput).trim().toLowerCase();
    const cleanedUser = userInput.trim();
    if (!activeTarget || !actionToCheck || (!cleanedUser && !selectedAppId)) {
      return;
    }
    if (actionOverride) {
      setCheckActionInput(actionOverride);
    }
    setCheckingAction(true);
    setCheckError(null);
    try {
      const res = await checkDataPermission(token, {
        user: cleanedUser || undefined,
        app_id: selectedAppId || undefined,
        target_type: activeTarget.type,
        target_id: activeTarget.id,
        action: actionToCheck,
      });
      setCheckResult(res);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        onUnauthorized();
        return;
      }
      setCheckResult(null);
      setCheckError(err instanceof Error ? err.message : "Check API call failed");
    } finally {
      setCheckingAction(false);
    }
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
  const canQuery = Boolean(activeTarget && (trimmedInput || selectedAppId));

  const checkPayloadPreview = useMemo(() => {
    if (!activeTarget) {
      return null;
    }
    const payload: Record<string, string> = {
      target_type: activeTarget.type,
      target_id: activeTarget.id,
      action: checkActionInput.trim().toLowerCase() || "select",
    };
    if (trimmedInput) {
      payload.user = trimmedInput;
    }
    if (selectedAppId) {
      payload.app_id = selectedAppId;
    }
    return payload;
  }, [activeTarget, checkActionInput, trimmedInput, selectedAppId]);

  return (
    <div className="space-y-6">
      <section className="rounded-2xl border border-slate-800 bg-slate-900/70 p-6">
        <div className="mb-4">
          <h2 className="text-base font-semibold text-white">
            Single Object Permission Lookup & Check API Test
          </h2>
          <p className="mt-1 text-xs text-slate-400">
            Pick a single data Object (Source / Resource / Document) and look up which operations a
            User, APP, or <code className="text-slate-300">User ∩ APP</code> can perform on it
            (leave User blank for <code className="text-slate-300">APP Only</code> mode)
          </p>
        </div>

        <form onSubmit={handleSubmit} className="space-y-4">
          {/* Row 1: Target Object */}
          <div className="grid gap-3 sm:grid-cols-3">
            <div>
              <label htmlFor="obj-source" className="block text-xs font-medium text-slate-300">
                1. Target Source
              </label>
              <select
                id="obj-source"
                value={selectedSourceId}
                onChange={(e) => {
                  setSelectedSourceId(e.target.value);
                  setSelectedResourceId("");
                  setSelectedDocumentId("");
                }}
                disabled={sourceOptions.length === 0}
                className="mt-1.5 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white outline-none focus:border-indigo-500 disabled:opacity-50"
              >
                {sourceOptions.length === 0 ? (
                  <option value="">No Sources yet</option>
                ) : (
                  sourceOptions.map((src) => (
                    <option key={src.id} value={src.id}>
                      {src.name}
                    </option>
                  ))
                )}
              </select>
            </div>

            <div>
              <label htmlFor="obj-resource" className="block text-xs font-medium text-slate-300">
                2. Target Resource (optional)
              </label>
              <select
                id="obj-resource"
                value={selectedResourceId}
                onChange={(e) => {
                  setSelectedResourceId(e.target.value);
                  setSelectedDocumentId("");
                }}
                disabled={!currentSource || currentSource.resources.length === 0}
                className="mt-1.5 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white outline-none focus:border-indigo-500 disabled:opacity-50"
              >
                <option value="">(Source Object itself)</option>
                {(currentSource?.resources ?? []).map((res) => (
                  <option key={res.id} value={res.id}>
                    {res.name}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label htmlFor="obj-document" className="block text-xs font-medium text-slate-300">
                3. Target Document (optional)
              </label>
              <select
                id="obj-document"
                value={selectedDocumentId}
                onChange={(e) => setSelectedDocumentId(e.target.value)}
                disabled={!currentResource || currentResource.documents.length === 0}
                className="mt-1.5 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white outline-none focus:border-indigo-500 disabled:opacity-50"
              >
                <option value="">(Resource Object itself)</option>
                {(currentResource?.documents ?? []).map((doc) => (
                  <option key={doc.id} value={doc.id}>
                    {doc.name}
                  </option>
                ))}
              </select>
            </div>
          </div>

          {/* Row 2: Subject (User + APP) */}
          <div className="grid gap-3 sm:grid-cols-[1.3fr_1fr_auto] sm:items-end">
            <div ref={comboboxRef} className="relative">
              <label htmlFor="obj-user" className="block text-xs font-medium text-slate-300">
                User (optional; leave blank and pick an APP for APP Only mode)
              </label>
              <div className="relative mt-1.5">
                <input
                  id="obj-user"
                  type="text"
                  autoComplete="off"
                  value={userInput}
                  onFocus={() => setDropdownOpen(true)}
                  onChange={(e) => {
                    setUserInput(e.target.value);
                    setDropdownOpen(true);
                  }}
                  placeholder="Search accounts, enter an external User, or leave blank for an APP Only query"
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 py-2 pl-3 pr-8 text-sm text-white placeholder-slate-500 outline-none transition focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/20"
                />
                {userInput && (
                  <button
                    type="button"
                    aria-label="Clear user"
                    onClick={() => {
                      setUserInput("");
                      setActiveQueryUser("");
                      setDropdownOpen(true);
                    }}
                    className="absolute right-2 top-1/2 -translate-y-1/2 rounded px-1.5 py-0.5 text-xs text-slate-400 hover:bg-slate-800 hover:text-white"
                  >
                    ×
                  </button>
                )}
              </div>

              {dropdownOpen && (
                <div className="absolute z-20 mt-1.5 max-h-60 w-full overflow-y-auto rounded-xl border border-slate-700 bg-slate-900 shadow-2xl">
                  {searchingUsers ? (
                    <div className="px-3.5 py-3 text-xs text-slate-400">Searching users...</div>
                  ) : (
                    <>
                      {suggestions.length > 0 ? (
                        <div className="py-1">
                          <p className="px-3 py-1 text-[11px] font-medium uppercase tracking-wider text-slate-500">
                            Platform user
                          </p>
                          {suggestions.map((user) => (
                            <button
                              key={user.id}
                              type="button"
                              onClick={() => handleSelectCandidate(user.username)}
                              className="flex w-full items-center justify-between gap-2 px-3.5 py-2 text-left text-sm text-slate-200 transition hover:bg-slate-800"
                            >
                              <span className="font-medium text-white">{user.username}</span>
                              {user.groups.length > 0 && (
                                <span className="text-[11px] text-slate-400">
                                  {user.groups.map((g) => g.name).join(", ")}
                                </span>
                              )}
                            </button>
                          ))}
                        </div>
                      ) : (
                        <div className="px-3.5 py-2.5 text-xs text-slate-500">
                          No matching platform users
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
                              Query as external user:
                              <strong className="ml-1 font-mono text-white">{trimmedInput}</strong>
                            </span>
                            <span className="rounded-full border border-amber-500/30 bg-amber-500/10 px-2 py-0.5 text-[10px] text-amber-300">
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
              <label htmlFor="obj-app" className="block text-xs font-medium text-slate-300">
                Via APP (optional; intersected with User when both are set)
              </label>
              <select
                id="obj-app"
                value={selectedAppId}
                onChange={(e) => setSelectedAppId(e.target.value)}
                className="mt-1.5 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white outline-none focus:border-fuchsia-500"
              >
                <option value="">(Any APP — User only)</option>
                {appOptions.map((appItem) => (
                  <option key={appItem.id} value={appItem.id}>
                    {appItem.name}
                  </option>
                ))}
              </select>
            </div>

            <button
              type="submit"
              disabled={querying || !canQuery}
              className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white transition hover:bg-indigo-500 disabled:cursor-not-allowed disabled:opacity-60"
            >
              {querying ? "Querying..." : "Query Object permissions"}
            </button>
          </div>
        </form>

        {error && (
          <div className="mt-4 rounded-lg border border-rose-500/30 bg-rose-500/10 px-3.5 py-2.5 text-sm text-rose-200">
            {error}
          </div>
        )}
      </section>

      {sourceOptions.length === 0 ? (
        <section className="rounded-2xl border border-slate-800 bg-slate-900/70 p-8 text-center text-sm text-slate-400">
          No data Sources yet. Create the data hierarchy under "Data Permissions" first.
        </section>
      ) : !canQuery ? (
        <section className="rounded-2xl border border-slate-800 bg-slate-900/70 p-8 text-center text-sm text-slate-400">
          Enter a user or select an APP to query the allowed operations on this Object.
        </section>
      ) : objectResult ? (
        <>
          {/* Object Actions Table */}
          <section className="rounded-2xl border border-slate-800 bg-slate-900/70 p-6">
            <div className="flex flex-wrap items-start justify-between gap-4 border-b border-slate-800 pb-4">
              <div className="space-y-1.5">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="rounded-md border border-indigo-500/40 bg-indigo-500/15 px-2 py-0.5 text-[11px] font-semibold text-indigo-200">
                    {LEVEL_LABEL[objectResult.target.target_type]}
                  </span>
                  <h3 className="text-base font-semibold text-white">{objectResult.target.path}</h3>
                  {objectResult.mode === "intersection" && (
                    <span className="rounded-full bg-emerald-500/15 px-2.5 py-0.5 text-xs font-medium text-emerald-200 ring-1 ring-emerald-500/30">
                      Intersection (User ∩ APP)
                    </span>
                  )}
                  {objectResult.mode === "app_only" && (
                    <span className="rounded-full bg-fuchsia-500/15 px-2.5 py-0.5 text-xs font-medium text-fuchsia-300 ring-1 ring-fuchsia-500/30">
                      APP Only
                    </span>
                  )}
                  {objectResult.mode === "user_only" && (
                    <span className="rounded-full bg-indigo-500/15 px-2.5 py-0.5 text-xs font-medium text-indigo-200 ring-1 ring-indigo-500/30">
                      User Only
                    </span>
                  )}
                  <span className="rounded-full bg-emerald-500/10 px-2.5 py-0.5 text-xs font-medium text-emerald-300 ring-1 ring-emerald-500/20">
                    Engine: {objectResult.engine}
                  </span>
                </div>
                <p className="font-mono text-[11px] text-slate-400">
                  Object ID: {objectResult.target.target_id}
                  {objectResult.user && ` · User: ${objectResult.user.username}`}
                  {objectResult.app && ` · APP: ${objectResult.app.name}`}
                </p>
              </div>

              <div className="text-right">
                <p className="text-xs text-slate-400">Allowed Actions</p>
                <div className="mt-1.5 flex flex-wrap justify-end gap-1.5">
                  {objectResult.allowed_actions.length > 0 ? (
                    objectResult.allowed_actions.map((name) => (
                      <span
                        key={name}
                        className="rounded-md border border-emerald-500/40 bg-emerald-500/15 px-2.5 py-0.5 font-mono text-xs font-semibold text-emerald-200"
                      >
                        {name}
                      </span>
                    ))
                  ) : (
                    <span className="rounded-md border border-slate-700 bg-slate-800/80 px-2.5 py-0.5 text-xs text-slate-400">
                      No allowed operations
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
                    <th className="px-4 py-3 font-medium">Final decision</th>
                    <th className="px-4 py-3 font-medium">Grant & inheritance source</th>
                    <th className="px-4 py-3 text-right font-medium">Check API</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/80">
                  {objectResult.actions.length === 0 ? (
                    <tr>
                      <td colSpan={4} className="px-4 py-8 text-center text-slate-400">
                        This Source has no Actions defined
                      </td>
                    </tr>
                  ) : (
                    objectResult.actions.map((item) => {
                      const allSources = [...item.sources, ...(item.app_sources ?? [])];
                      return (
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
                                {item.allowed ? "Allow" : "Deny"}
                              </span>
                              {objectResult.mode === "intersection" && (
                                <span className="text-[11px] text-slate-400">
                                  User {item.user_allowed ? "✓" : "✗"} / APP{" "}
                                  {item.app_allowed ? "✓" : "✗"}
                                </span>
                              )}
                            </div>
                          </td>
                          <td className="px-4 py-3">
                            {allSources.length > 0 ? (
                              <div className="flex flex-wrap gap-1.5">
                                {allSources.map((src, idx) => (
                                  <span
                                    key={`${src.target_id}-${src.subject_type}-${src.subject_label}-${idx}`}
                                    className={`rounded-full border px-2 py-0.5 text-xs font-medium ${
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
                                      ? "user:*"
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
                          <td className="px-4 py-3 text-right">
                            <button
                              type="button"
                              disabled={checkingAction}
                              onClick={() => void handleRunCheckApi(item.name)}
                              className="rounded-md border border-slate-700 bg-slate-800 px-2.5 py-1 text-xs font-medium text-slate-200 transition hover:border-indigo-500 hover:text-white disabled:opacity-50"
                            >
                              Test Check
                            </button>
                          </td>
                        </tr>
                      );
                    })
                  )}
                </tbody>
              </table>
            </div>
          </section>

          {/* Single Action Check API Playground */}
          <section className="rounded-2xl border border-slate-800 bg-slate-900/70 p-6">
            <div className="mb-3">
              <h3 className="text-sm font-semibold text-white">
                Single Action Check API Test (
                <code className="text-indigo-300">POST /api/v1/pdp/data/check</code>)
              </h3>
              <p className="mt-1 text-xs text-slate-400">
                Enter any Action name (including undefined ones) to see the decision and raw JSON an
                external system would get from the Check API
              </p>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <input
                type="text"
                aria-label="Action name to test"
                value={checkActionInput}
                onChange={(e) => setCheckActionInput(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter") {
                    e.preventDefault();
                    void handleRunCheckApi();
                  }
                }}
                placeholder="Enter an Action (e.g. select, insert, export)"
                className="min-w-[220px] flex-1 rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 font-mono text-xs text-white placeholder-slate-500 outline-none focus:border-indigo-500"
              />
              <button
                type="button"
                disabled={checkingAction || !checkActionInput.trim()}
                onClick={() => void handleRunCheckApi()}
                className="rounded-lg bg-emerald-600 px-4 py-2 text-xs font-semibold text-white transition hover:bg-emerald-500 disabled:opacity-50"
              >
                {checkingAction ? "Calling..." : "Call Check API"}
              </button>
            </div>

            {checkError && (
              <div className="mt-3 rounded-lg border border-rose-500/30 bg-rose-500/10 px-3.5 py-2 text-xs text-rose-200">
                {checkError}
              </div>
            )}

            <div className="mt-4 grid gap-4 lg:grid-cols-2">
              <div className="rounded-xl border border-slate-800 bg-slate-950/60 p-3.5">
                <p className="mb-2 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                  Request Payload
                </p>
                <pre className="overflow-x-auto font-mono text-xs text-slate-300">
                  {JSON.stringify(checkPayloadPreview, null, 2)}
                </pre>
              </div>

              <div className="rounded-xl border border-slate-800 bg-slate-950/60 p-3.5">
                <div className="mb-2 flex items-center justify-between">
                  <p className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                    Response
                  </p>
                  {checkResult && (
                    <span
                      className={`rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${
                        checkResult.allowed
                          ? "bg-emerald-500/20 text-emerald-300 ring-1 ring-emerald-500/40"
                          : "bg-rose-500/20 text-rose-300 ring-1 ring-rose-500/40"
                      }`}
                    >
                      {checkResult.allowed ? "ALLOW" : "DENY"}
                    </span>
                  )}
                </div>
                {checkResult ? (
                  <pre className="max-h-60 overflow-auto font-mono text-xs text-slate-200">
                    {JSON.stringify(checkResult, null, 2)}
                  </pre>
                ) : (
                  <p className="py-6 text-center text-xs text-slate-500">
                    Click "Call Check API" or "Test Check" in the table above to see a live response
                  </p>
                )}
              </div>
            </div>
          </section>
        </>
      ) : null}
    </div>
  );
}
