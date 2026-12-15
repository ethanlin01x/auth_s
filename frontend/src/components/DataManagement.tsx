import { type FormEvent, useCallback, useEffect, useMemo, useState } from "react";
import { UserIdentifierCombobox } from "@/components/UserIdentifierCombobox";
import {
  ApiError,
  createDataDocument,
  createDataGrant,
  createDataResource,
  createDataSource,
  createDataSourceAction,
  createGlobalDataAction,
  deleteDataDocument,
  deleteDataGrant,
  deleteDataResource,
  deleteDataSource,
  deleteDataSourceAction,
  deleteGlobalDataAction,
  listAppOptions,
  listDataGrants,
  listDataSources,
  listGlobalDataActions,
  listGroups,
  listUsers,
  updateDataSourceOwner,
  type AppOptionItem,
  type DataDocumentItem,
  type DataNodeGrantsResponse,
  type DataResourceItem,
  type DataSourceItem,
  type DataSubjectType,
  type DataTargetType,
  type GlobalDataActionItem,
  type GroupItem,
  type User,
} from "@/lib/api";

interface DataManagementProps {
  token: string;
  currentUser: User;
  onUnauthorized: () => void;
}

interface SelectedNode {
  targetType: DataTargetType;
  targetId: string;
}

const TARGET_BADGE: Record<DataTargetType, { label: string; className: string }> = {
  source: {
    label: "SOURCE",
    className: "border-indigo-500/40 bg-indigo-500/15 text-indigo-200",
  },
  resource: {
    label: "RESOURCE",
    className: "border-sky-500/40 bg-sky-500/15 text-sky-200",
  },
  document: {
    label: "DOCUMENT",
    className: "border-amber-500/40 bg-amber-500/15 text-amber-200",
  },
};

function SubjectBadge({
  subjectType,
  label,
  isExternal = false,
}: {
  subjectType: DataSubjectType;
  label: string;
  isExternal?: boolean;
}) {
  if (subjectType === "public") {
    return (
      <span className="rounded-full border border-sky-500/40 bg-sky-500/15 px-2 py-0.5 text-xs font-medium text-sky-200">
        {label}
      </span>
    );
  }
  if (subjectType === "group") {
    return (
      <span className="rounded-full border border-indigo-500/30 bg-indigo-500/10 px-2 py-0.5 text-xs font-medium text-indigo-200">
        Group: {label}
      </span>
    );
  }
  if (subjectType === "app") {
    return (
      <span className="rounded-full border border-fuchsia-500/30 bg-fuchsia-500/10 px-2 py-0.5 text-xs font-medium text-fuchsia-200">
        APP: {label}
      </span>
    );
  }
  if (isExternal) {
    return (
      <span className="inline-flex items-center gap-1.5 rounded-full border border-amber-500/35 bg-amber-500/10 px-2 py-0.5 text-xs font-medium text-amber-200">
        <span>User: {label}</span>
        <span className="rounded bg-amber-500/20 px-1 py-0.5 text-[10px] font-semibold text-amber-300">
          External
        </span>
      </span>
    );
  }
  return (
    <span className="rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2 py-0.5 text-xs font-medium text-emerald-200">
      User: {label}
    </span>
  );
}

export function DataManagement({ token, currentUser, onUnauthorized }: DataManagementProps) {
  const [globalActions, setGlobalActions] = useState<GlobalDataActionItem[]>([]);
  const [newGlobalActionName, setNewGlobalActionName] = useState("");
  const [confirmDeleteGlobalId, setConfirmDeleteGlobalId] = useState<string | null>(null);

  const [sources, setSources] = useState<DataSourceItem[]>([]);
  const [users, setUsers] = useState<User[]>([]);
  const [groups, setGroups] = useState<GroupItem[]>([]);
  const [apps, setApps] = useState<AppOptionItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const [selected, setSelected] = useState<SelectedNode | null>(null);
  const [grantsData, setGrantsData] = useState<DataNodeGrantsResponse | null>(null);
  const [loadingGrants, setLoadingGrants] = useState(false);

  const [newSourceName, setNewSourceName] = useState("");
  const [newSourceOwnerId, setNewSourceOwnerId] = useState(currentUser.id);
  const [newResourceInput, setNewResourceInput] = useState<{
    sourceId: string;
    name: string;
  } | null>(null);
  const [newDocInput, setNewDocInput] = useState<{ resourceId: string; name: string } | null>(null);
  const [newActionName, setNewActionName] = useState("");

  const [grantActionId, setGrantActionId] = useState("");
  const [grantSubjectType, setGrantSubjectType] = useState<DataSubjectType>("group");
  const [grantSubjectId, setGrantSubjectId] = useState("");

  const [confirmDeleteNode, setConfirmDeleteNode] = useState(false);
  const [busyKey, setBusyKey] = useState<string | null>(null);

  const loadAll = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [globalActionsData, sourcesData, usersData, groupsData, appsData] = await Promise.all([
        listGlobalDataActions(token),
        listDataSources(token),
        listUsers(token),
        listGroups(token),
        listAppOptions(token),
      ]);
      setGlobalActions(globalActionsData);
      setSources(sourcesData);
      setUsers(usersData);
      setGroups(groupsData);
      setApps(appsData);
      setNewSourceOwnerId((prev) =>
        usersData.some((u) => u.id === prev) ? prev : (usersData[0]?.id ?? currentUser.id),
      );
      setSelected((prev) => {
        if (prev) {
          const exists = sourcesData.some(
            (s) =>
              (prev.targetType === "source" && s.id === prev.targetId) ||
              s.resources.some(
                (r) =>
                  (prev.targetType === "resource" && r.id === prev.targetId) ||
                  r.documents.some((d) => prev.targetType === "document" && d.id === prev.targetId),
              ),
          );
          if (exists) {
            return prev;
          }
        }
        return sourcesData[0] ? { targetType: "source", targetId: sourcesData[0].id } : null;
      });
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        onUnauthorized();
        return;
      }
      setError(err instanceof Error ? err.message : "Failed to load data permission settings");
    } finally {
      setLoading(false);
    }
  }, [token, currentUser.id, onUnauthorized]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const selectedContext = useMemo(() => {
    if (!selected) {
      return null;
    }
    for (const source of sources) {
      if (selected.targetType === "source" && source.id === selected.targetId) {
        return {
          source,
          resource: null as DataResourceItem | null,
          document: null as DataDocumentItem | null,
          path: source.name,
        };
      }
      for (const resource of source.resources) {
        if (selected.targetType === "resource" && resource.id === selected.targetId) {
          return {
            source,
            resource,
            document: null as DataDocumentItem | null,
            path: `${source.name} / ${resource.name}`,
          };
        }
        for (const doc of resource.documents) {
          if (selected.targetType === "document" && doc.id === selected.targetId) {
            return {
              source,
              resource,
              document: doc,
              path: `${source.name} / ${resource.name} / ${doc.name}`,
            };
          }
        }
      }
    }
    return null;
  }, [selected, sources]);

  const loadGrants = useCallback(
    async (node: SelectedNode) => {
      setLoadingGrants(true);
      try {
        const data = await listDataGrants(token, node.targetType, node.targetId);
        setGrantsData(data);
      } catch (err) {
        if (err instanceof ApiError && err.status === 401) {
          onUnauthorized();
          return;
        }
        setError(err instanceof Error ? err.message : "Failed to load node grants");
      } finally {
        setLoadingGrants(false);
      }
    },
    [token, onUnauthorized],
  );

  useEffect(() => {
    setConfirmDeleteNode(false);
    if (selected) {
      void loadGrants(selected);
    } else {
      setGrantsData(null);
    }
  }, [selected, loadGrants]);

  useEffect(() => {
    const actions = selectedContext?.source.actions ?? [];
    setGrantActionId((prev) =>
      actions.some((a) => a.id === prev) ? prev : (actions[0]?.id ?? ""),
    );
  }, [selectedContext]);

  useEffect(() => {
    if (grantSubjectType === "group") {
      setGrantSubjectId((prev) =>
        groups.some((g) => g.id === prev) ? prev : (groups[0]?.id ?? ""),
      );
    } else if (grantSubjectType === "user") {
      setGrantSubjectId((prev) =>
        prev === "*" || groups.some((g) => g.id === prev) || apps.some((a) => a.id === prev)
          ? ""
          : prev,
      );
    } else if (grantSubjectType === "app") {
      setGrantSubjectId((prev) => (apps.some((a) => a.id === prev) ? prev : (apps[0]?.id ?? "")));
    } else {
      setGrantSubjectId("*");
    }
  }, [grantSubjectType, groups, apps]);

  const handleAddGlobalAction = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const cleaned = newGlobalActionName.trim().toLowerCase();
    if (!cleaned) {
      return;
    }
    setError(null);
    setNotice(null);
    setBusyKey("add-global-action");
    try {
      const created = await createGlobalDataAction(token, cleaned);
      setNewGlobalActionName("");
      await loadAll();
      setNotice(
        `Added system-wide data Action "${created.name}" (automatically applied to ${created.applied_sources_count} existing Source(s))`,
      );
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        onUnauthorized();
        return;
      }
      setError(err instanceof Error ? err.message : "Failed to add system-wide Action");
    } finally {
      setBusyKey(null);
    }
  };

  const handleDeleteGlobalAction = async (target: GlobalDataActionItem) => {
    setError(null);
    setNotice(null);
    setBusyKey(`delete-global:${target.id}`);
    try {
      await deleteGlobalDataAction(token, target.id);
      setConfirmDeleteGlobalId(null);
      await loadAll();
      if (selected) {
        await loadGrants(selected);
      }
      setNotice(`Removed system-wide data Action "${target.name}" from all Sources`);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        onUnauthorized();
        return;
      }
      setError(err instanceof Error ? err.message : "Failed to remove system-wide Action");
    } finally {
      setBusyKey(null);
    }
  };

  const handleChangeSourceOwner = async (
    sourceId: string,
    currentOwnerId: string,
    nextOwnerId: string,
  ) => {
    if (!nextOwnerId || nextOwnerId === currentOwnerId) {
      return;
    }
    setError(null);
    setNotice(null);
    setBusyKey(`owner-source:${sourceId}`);
    try {
      const updated = await updateDataSourceOwner(token, sourceId, nextOwnerId);
      setSources((prev) => prev.map((s) => (s.id === updated.id ? updated : s)));
      setNotice(`Changed Owner of Source "${updated.name}" to "${updated.owner_username}"`);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        onUnauthorized();
        return;
      }
      setError(err instanceof Error ? err.message : "Failed to change Source Owner");
    } finally {
      setBusyKey(null);
    }
  };

  const handleCreateSource = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const cleaned = newSourceName.trim();
    if (!cleaned) {
      return;
    }
    setError(null);
    setNotice(null);
    setBusyKey("create-source");
    try {
      const created = await createDataSource(token, cleaned, newSourceOwnerId || currentUser.id);
      setSources((prev) => [...prev, created].sort((a, b) => a.name.localeCompare(b.name)));
      setNewSourceName("");
      setSelected({ targetType: "source", targetId: created.id });
      setNotice(
        `Created Source "${created.name}" (Owner: ${created.owner_username}, with system-wide default Actions)`,
      );
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        onUnauthorized();
        return;
      }
      setError(err instanceof Error ? err.message : "Failed to create Source");
    } finally {
      setBusyKey(null);
    }
  };

  const handleCreateResource = async (sourceId: string, rawName: string) => {
    const cleaned = rawName.trim();
    if (!cleaned) {
      return;
    }
    setError(null);
    setNotice(null);
    setBusyKey(`create-resource:${sourceId}`);
    try {
      const created = await createDataResource(token, sourceId, cleaned);
      setSources((prev) =>
        prev.map((s) =>
          s.id === sourceId
            ? {
                ...s,
                resources: [...s.resources, created].sort((a, b) => a.name.localeCompare(b.name)),
              }
            : s,
        ),
      );
      setNewResourceInput(null);
      setSelected({ targetType: "resource", targetId: created.id });
      setNotice(`Created Resource "${created.name}"`);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        onUnauthorized();
        return;
      }
      setError(err instanceof Error ? err.message : "Failed to create Resource");
    } finally {
      setBusyKey(null);
    }
  };

  const handleCreateDocument = async (sourceId: string, resourceId: string, rawName: string) => {
    const cleaned = rawName.trim();
    if (!cleaned) {
      return;
    }
    setError(null);
    setNotice(null);
    setBusyKey(`create-doc:${resourceId}`);
    try {
      const created = await createDataDocument(token, resourceId, cleaned);
      setSources((prev) =>
        prev.map((s) =>
          s.id === sourceId
            ? {
                ...s,
                resources: s.resources.map((r) =>
                  r.id === resourceId
                    ? {
                        ...r,
                        documents: [...r.documents, created].sort((a, b) =>
                          a.name.localeCompare(b.name),
                        ),
                      }
                    : r,
                ),
              }
            : s,
        ),
      );
      setNewDocInput(null);
      setSelected({ targetType: "document", targetId: created.id });
      setNotice(`Created Document "${created.name}"`);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        onUnauthorized();
        return;
      }
      setError(err instanceof Error ? err.message : "Failed to create Document");
    } finally {
      setBusyKey(null);
    }
  };

  const handleDeleteSelectedNode = async () => {
    if (!selected || !selectedContext) {
      return;
    }
    setError(null);
    setNotice(null);
    setBusyKey("delete-node");
    try {
      if (selected.targetType === "source") {
        await deleteDataSource(token, selected.targetId);
        setNotice(`Deleted Source "${selectedContext.source.name}"`);
      } else if (selected.targetType === "resource") {
        await deleteDataResource(token, selected.targetId);
        setNotice(`Deleted Resource "${selectedContext.resource?.name ?? ""}"`);
      } else {
        await deleteDataDocument(token, selected.targetId);
        setNotice(`Deleted Document "${selectedContext.document?.name ?? ""}"`);
      }
      setConfirmDeleteNode(false);
      await loadAll();
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        onUnauthorized();
        return;
      }
      setError(err instanceof Error ? err.message : "Failed to delete node");
    } finally {
      setBusyKey(null);
    }
  };

  const handleAddSourceAction = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!selectedContext) {
      return;
    }
    const cleaned = newActionName.trim().toLowerCase();
    if (!cleaned) {
      return;
    }
    setError(null);
    setNotice(null);
    setBusyKey("add-action");
    try {
      const created = await createDataSourceAction(token, selectedContext.source.id, cleaned);
      setSources((prev) =>
        prev.map((s) =>
          s.id === selectedContext.source.id
            ? {
                ...s,
                actions: [...s.actions, created].sort((a, b) => a.name.localeCompare(b.name)),
              }
            : s,
        ),
      );
      setNewActionName("");
      setNotice(`Added Action "${created.name}" to Source "${selectedContext.source.name}"`);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        onUnauthorized();
        return;
      }
      setError(err instanceof Error ? err.message : "Failed to add Action");
    } finally {
      setBusyKey(null);
    }
  };

  const handleDeleteSourceAction = async (actionId: string, actionName: string) => {
    if (!selectedContext || !selected) {
      return;
    }
    setError(null);
    setNotice(null);
    setBusyKey(`delete-action:${actionId}`);
    try {
      await deleteDataSourceAction(token, selectedContext.source.id, actionId);
      setSources((prev) =>
        prev.map((s) =>
          s.id === selectedContext.source.id
            ? { ...s, actions: s.actions.filter((a) => a.id !== actionId) }
            : s,
        ),
      );
      await loadGrants(selected);
      setNotice(`Removed Action "${actionName}"`);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        onUnauthorized();
        return;
      }
      setError(err instanceof Error ? err.message : "Failed to remove Action");
    } finally {
      setBusyKey(null);
    }
  };

  const handleCreateGrant = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!selected || !grantActionId) {
      return;
    }
    if (grantSubjectType !== "public" && !grantSubjectId.trim()) {
      return;
    }
    setError(null);
    setNotice(null);
    setBusyKey("create-grant");
    try {
      const created = await createDataGrant(token, {
        target_type: selected.targetType,
        target_id: selected.targetId,
        action_id: grantActionId,
        subject_type: grantSubjectType,
        subject_id: grantSubjectType === "public" ? "*" : grantSubjectId.trim(),
      });
      setGrantsData((prev) =>
        prev ? { ...prev, direct_grants: [...prev.direct_grants, created] } : prev,
      );
      if (grantSubjectType === "user") {
        setGrantSubjectId("");
      }
      setNotice(
        `Granted ${created.action_name} to ${created.subject_label}${created.subject_is_external ? " (external user)" : ""}`,
      );
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        onUnauthorized();
        return;
      }
      setError(err instanceof Error ? err.message : "Failed to add grant");
    } finally {
      setBusyKey(null);
    }
  };

  const handleDeleteGrant = async (grantId: string) => {
    setError(null);
    setNotice(null);
    setBusyKey(`delete-grant:${grantId}`);
    try {
      await deleteDataGrant(token, grantId);
      setGrantsData((prev) =>
        prev
          ? { ...prev, direct_grants: prev.direct_grants.filter((g) => g.id !== grantId) }
          : prev,
      );
      setNotice("Data grant revoked");
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        onUnauthorized();
        return;
      }
      setError(err instanceof Error ? err.message : "Failed to revoke grant");
    } finally {
      setBusyKey(null);
    }
  };

  return (
    <div className="space-y-4">
      {error && (
        <div className="rounded-xl border border-rose-500/30 bg-rose-500/10 px-4 py-3 text-sm text-rose-200">
          {error}
        </div>
      )}
      {notice && (
        <div className="rounded-xl border border-emerald-500/30 bg-emerald-500/10 px-4 py-3 text-sm text-emerald-200">
          {notice}
        </div>
      )}

      {/* System-wide Data Actions manager */}
      <section className="rounded-2xl border border-slate-800 bg-slate-900/70 p-5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h2 className="text-sm font-semibold text-white">
              System-wide Data Actions (shared by all Sources)
            </h2>
            <p className="mt-1 text-xs text-slate-400">
              {currentUser.is_admin
                ? "Actions added here are automatically applied to all existing and future Sources and wired into the SpiceDB three-level inheritance chain"
                : "System-wide Actions maintained by system administrators (Source Owners can still add custom Actions to their own Sources)"}
            </p>
          </div>
          <span className="rounded-full bg-indigo-500/10 px-2.5 py-0.5 text-xs text-indigo-200 ring-1 ring-indigo-500/20">
            {globalActions.length} system-wide Action(s)
          </span>
        </div>

        <div className="mt-3 flex flex-wrap items-center gap-2">
          {globalActions.length === 0 ? (
            <span className="text-xs text-slate-500">No system-wide Actions yet</span>
          ) : (
            globalActions.map((act) => {
              const isConfirming = confirmDeleteGlobalId === act.id;
              const isDeleting = busyKey === `delete-global:${act.id}`;
              return currentUser.is_admin && isConfirming ? (
                <span
                  key={act.id}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-rose-500/40 bg-rose-500/15 px-2.5 py-1 text-xs text-rose-200"
                >
                  <span className="font-mono font-semibold">{act.name}</span>
                  <button
                    type="button"
                    disabled={isDeleting}
                    onClick={() => void handleDeleteGlobalAction(act)}
                    className="rounded bg-rose-600 px-1.5 py-0.5 text-[11px] font-medium text-white hover:bg-rose-500 disabled:opacity-50"
                  >
                    {isDeleting ? "Removing..." : "Confirm system-wide removal"}
                  </button>
                  <button
                    type="button"
                    onClick={() => setConfirmDeleteGlobalId(null)}
                    className="rounded bg-slate-800 px-1.5 py-0.5 text-[11px] text-slate-300 hover:bg-slate-700"
                  >
                    Cancel
                  </button>
                </span>
              ) : (
                <span
                  key={act.id}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-sky-500/35 bg-sky-500/10 px-2.5 py-1 font-mono text-xs font-semibold text-sky-200"
                >
                  <span>{act.name}</span>
                  {currentUser.is_admin && (
                    <button
                      type="button"
                      onClick={() => setConfirmDeleteGlobalId(act.id)}
                      title={`Remove Action ${act.name} system-wide`}
                      className="rounded px-1 text-sky-300 hover:bg-sky-500/30 hover:text-white"
                    >
                      ×
                    </button>
                  )}
                </span>
              );
            })
          )}
        </div>

        {currentUser.is_admin && (
          <form
            onSubmit={(e) => void handleAddGlobalAction(e)}
            className="mt-3 flex flex-wrap gap-2"
          >
            <input
              type="text"
              value={newGlobalActionName}
              onChange={(e) => setNewGlobalActionName(e.target.value)}
              placeholder="Enter an Action to apply system-wide (e.g. export, download, approve)"
              className="min-w-[260px] flex-1 rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-white placeholder-slate-500 outline-none focus:border-sky-500"
            />
            <button
              type="submit"
              disabled={!newGlobalActionName.trim() || busyKey === "add-global-action"}
              className="rounded-lg bg-sky-600 px-3.5 py-1.5 text-xs font-medium text-white transition hover:bg-sky-500 disabled:opacity-50"
            >
              {busyKey === "add-global-action" ? "Applying..." : "+ Add system-wide Action"}
            </button>
          </form>
        )}
      </section>

      <div className="grid gap-6 lg:grid-cols-[340px_1fr]">
        {/* Left column: 3-tier hierarchy tree */}
        <aside className="rounded-2xl border border-slate-800 bg-slate-900/70 p-4">
          <div className="mb-3 flex items-center justify-between">
            <div>
              <h2 className="text-sm font-semibold text-white">Data Hierarchy</h2>
              <p className="text-[11px] text-slate-400">
                {currentUser.is_admin
                  ? "Source > Resource > Document"
                  : "Showing only Sources you own"}
              </p>
            </div>
            <button
              type="button"
              onClick={() => void loadAll()}
              disabled={loading}
              className="rounded-md border border-slate-700 bg-slate-800 px-2 py-1 text-[11px] text-slate-300 hover:bg-slate-700"
            >
              Reload
            </button>
          </div>

          {currentUser.is_admin && (
            <form onSubmit={(e) => void handleCreateSource(e)} className="mb-4 space-y-2">
              <div className="flex gap-1.5">
                <input
                  type="text"
                  required
                  value={newSourceName}
                  onChange={(e) => setNewSourceName(e.target.value)}
                  placeholder="New Source (e.g. postgres_prod)"
                  className="min-w-0 flex-1 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-white placeholder-slate-500 outline-none focus:border-indigo-500"
                />
                <button
                  type="submit"
                  disabled={busyKey === "create-source"}
                  className="shrink-0 rounded-lg bg-indigo-600 px-2.5 py-1.5 text-xs font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
                >
                  + Source
                </button>
              </div>
              <div className="flex items-center gap-2">
                <label htmlFor="new-source-owner" className="shrink-0 text-[11px] text-slate-400">
                  Owner:{" "}
                </label>
                <select
                  id="new-source-owner"
                  value={newSourceOwnerId}
                  onChange={(e) => setNewSourceOwnerId(e.target.value)}
                  disabled={users.length === 0}
                  className="min-w-0 flex-1 rounded-md border border-slate-700 bg-slate-950 px-2 py-1 text-xs text-slate-200 outline-none focus:border-indigo-500"
                >
                  {users.map((user) => (
                    <option key={user.id} value={user.id}>
                      {user.username}
                      {user.id === currentUser.id ? " (you)" : ""}
                    </option>
                  ))}
                </select>
              </div>
            </form>
          )}

          {loading && sources.length === 0 ? (
            <p className="py-6 text-center text-xs text-slate-400">Loading data tree...</p>
          ) : sources.length === 0 ? (
            <p className="rounded-lg border border-dashed border-slate-800 px-3 py-8 text-center text-xs text-slate-500">
              {currentUser.is_admin
                ? "No Sources yet"
                : "You don't own any data Source yet. Ask a system administrator to assign one"}
            </p>
          ) : (
            <div className="space-y-2">
              {sources.map((source) => {
                const isSourceSelected =
                  selected?.targetType === "source" && selected.targetId === source.id;
                const addingRes = newResourceInput?.sourceId === source.id;

                return (
                  <div
                    key={source.id}
                    className="rounded-xl border border-slate-800/90 bg-slate-950/40 p-2"
                  >
                    <div className="flex items-center justify-between gap-1">
                      <button
                        type="button"
                        onClick={() => setSelected({ targetType: "source", targetId: source.id })}
                        className={`flex min-w-0 flex-1 items-center gap-2 rounded-lg px-2 py-1.5 text-left text-xs font-medium transition ${
                          isSourceSelected
                            ? "bg-indigo-600/25 text-white ring-1 ring-indigo-500/50"
                            : "text-slate-200 hover:bg-slate-800/70"
                        }`}
                      >
                        <span className="rounded border border-indigo-500/40 bg-indigo-500/15 px-1.5 py-0.5 text-[10px] font-semibold text-indigo-300">
                          SRC
                        </span>
                        <span className="truncate">{source.name}</span>
                        {currentUser.is_admin && (
                          <span className="ml-auto shrink-0 rounded bg-slate-800/80 px-1.5 py-0.5 text-[10px] font-normal text-slate-400">
                            {source.owner_username}
                          </span>
                        )}
                      </button>
                      <button
                        type="button"
                        onClick={() =>
                          setNewResourceInput(addingRes ? null : { sourceId: source.id, name: "" })
                        }
                        title="New Resource"
                        className="shrink-0 rounded px-1.5 py-1 text-[11px] text-sky-300 hover:bg-sky-500/15"
                      >
                        + RES
                      </button>
                    </div>

                    {addingRes && newResourceInput && (
                      <div className="mt-2 flex gap-1 pl-3">
                        <input
                          type="text"
                          autoFocus
                          value={newResourceInput.name}
                          onChange={(e) =>
                            setNewResourceInput({ sourceId: source.id, name: e.target.value })
                          }
                          onKeyDown={(e) => {
                            if (e.key === "Enter") {
                              e.preventDefault();
                              void handleCreateResource(source.id, newResourceInput.name);
                            }
                          }}
                          placeholder="Enter Resource name"
                          className="min-w-0 flex-1 rounded border border-slate-700 bg-slate-900 px-2 py-1 text-xs text-white outline-none focus:border-sky-500"
                        />
                        <button
                          type="button"
                          onClick={() =>
                            void handleCreateResource(source.id, newResourceInput.name)
                          }
                          className="rounded bg-sky-600 px-2 py-1 text-[11px] font-medium text-white hover:bg-sky-500"
                        >
                          Create
                        </button>
                      </div>
                    )}

                    {source.resources.length > 0 && (
                      <div className="mt-1.5 space-y-1 border-l border-slate-800 pl-3 ml-2.5">
                        {source.resources.map((resource) => {
                          const isResSelected =
                            selected?.targetType === "resource" &&
                            selected.targetId === resource.id;
                          const addingDoc = newDocInput?.resourceId === resource.id;

                          return (
                            <div key={resource.id} className="space-y-1">
                              <div className="flex items-center justify-between gap-1">
                                <button
                                  type="button"
                                  onClick={() =>
                                    setSelected({ targetType: "resource", targetId: resource.id })
                                  }
                                  className={`flex min-w-0 flex-1 items-center gap-2 rounded-lg px-2 py-1 text-left text-xs transition ${
                                    isResSelected
                                      ? "bg-sky-600/25 text-white ring-1 ring-sky-500/50"
                                      : "text-slate-300 hover:bg-slate-800/70"
                                  }`}
                                >
                                  <span className="rounded border border-sky-500/40 bg-sky-500/15 px-1.5 py-0.5 text-[10px] font-semibold text-sky-300">
                                    RES
                                  </span>
                                  <span className="truncate">{resource.name}</span>
                                </button>
                                <button
                                  type="button"
                                  onClick={() =>
                                    setNewDocInput(
                                      addingDoc ? null : { resourceId: resource.id, name: "" },
                                    )
                                  }
                                  title="New Document"
                                  className="shrink-0 rounded px-1.5 py-1 text-[11px] text-amber-300 hover:bg-amber-500/15"
                                >
                                  + DOC
                                </button>
                              </div>

                              {addingDoc && newDocInput && (
                                <div className="flex gap-1 pl-3">
                                  <input
                                    type="text"
                                    autoFocus
                                    value={newDocInput.name}
                                    onChange={(e) =>
                                      setNewDocInput({
                                        resourceId: resource.id,
                                        name: e.target.value,
                                      })
                                    }
                                    onKeyDown={(e) => {
                                      if (e.key === "Enter") {
                                        e.preventDefault();
                                        void handleCreateDocument(
                                          source.id,
                                          resource.id,
                                          newDocInput.name,
                                        );
                                      }
                                    }}
                                    placeholder="Enter Document name"
                                    className="min-w-0 flex-1 rounded border border-slate-700 bg-slate-900 px-2 py-1 text-xs text-white outline-none focus:border-amber-500"
                                  />
                                  <button
                                    type="button"
                                    onClick={() =>
                                      void handleCreateDocument(
                                        source.id,
                                        resource.id,
                                        newDocInput.name,
                                      )
                                    }
                                    className="rounded bg-amber-600 px-2 py-1 text-[11px] font-medium text-white hover:bg-amber-500"
                                  >
                                    Create
                                  </button>
                                </div>
                              )}

                              {resource.documents.length > 0 && (
                                <div className="space-y-0.5 border-l border-slate-800 pl-3 ml-2.5">
                                  {resource.documents.map((doc) => {
                                    const isDocSelected =
                                      selected?.targetType === "document" &&
                                      selected.targetId === doc.id;
                                    return (
                                      <button
                                        key={doc.id}
                                        type="button"
                                        onClick={() =>
                                          setSelected({
                                            targetType: "document",
                                            targetId: doc.id,
                                          })
                                        }
                                        className={`flex w-full items-center gap-2 rounded-lg px-2 py-1 text-left text-xs transition ${
                                          isDocSelected
                                            ? "bg-amber-600/25 text-white ring-1 ring-amber-500/50"
                                            : "text-slate-300 hover:bg-slate-800/70"
                                        }`}
                                      >
                                        <span className="rounded border border-amber-500/40 bg-amber-500/15 px-1.5 py-0.5 text-[10px] font-semibold text-amber-300">
                                          DOC
                                        </span>
                                        <span className="truncate">{doc.name}</span>
                                      </button>
                                    );
                                  })}
                                </div>
                              )}
                            </div>
                          );
                        })}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </aside>

        {/* Right column: Selected node config & grants */}
        <div className="space-y-6">
          {!selected || !selectedContext ? (
            <section className="rounded-2xl border border-slate-800 bg-slate-900/70 p-10 text-center text-sm text-slate-400">
              Create or select a Source / Resource / Document on the left to manage its Actions and
              data permissions.
            </section>
          ) : (
            <>
              {/* Node Header */}
              <section className="rounded-2xl border border-slate-800 bg-slate-900/70 p-6">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div>
                    <div className="flex flex-wrap items-center gap-2.5">
                      <span
                        className={`rounded-md border px-2 py-0.5 text-[11px] font-semibold ${TARGET_BADGE[selected.targetType].className}`}
                      >
                        {TARGET_BADGE[selected.targetType].label}
                      </span>
                      <h2 className="text-lg font-bold text-white">{selectedContext.path}</h2>
                      {currentUser.is_admin &&
                      selected.targetType === "source" &&
                      users.length > 0 ? (
                        <label className="inline-flex items-center gap-1.5 rounded-full bg-slate-800 px-2.5 py-0.5 text-xs text-slate-300">
                          <span>Owner:</span>
                          <select
                            aria-label={`Change Owner of ${selectedContext.source.name}`}
                            value={selectedContext.source.owner_id}
                            disabled={busyKey === `owner-source:${selectedContext.source.id}`}
                            onChange={(e) =>
                              void handleChangeSourceOwner(
                                selectedContext.source.id,
                                selectedContext.source.owner_id,
                                e.target.value,
                              )
                            }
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
                          Owner:{" "}
                          <strong className="text-white">
                            {selectedContext.source.owner_username}
                          </strong>
                        </span>
                      )}
                    </div>
                    <p className="mt-1 font-mono text-xs text-slate-500">{selected.targetId}</p>
                  </div>

                  {(selected.targetType !== "source" || currentUser.is_admin) && (
                    <div>
                      {confirmDeleteNode ? (
                        <div className="inline-flex items-center gap-2">
                          <button
                            type="button"
                            disabled={busyKey === "delete-node"}
                            onClick={() => void handleDeleteSelectedNode()}
                            className="rounded-md bg-rose-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-rose-500 disabled:opacity-50"
                          >
                            {busyKey === "delete-node" ? "Deleting..." : "Confirm delete"}
                          </button>
                          <button
                            type="button"
                            onClick={() => setConfirmDeleteNode(false)}
                            className="rounded-md border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs text-slate-300 hover:bg-slate-700"
                          >
                            Cancel
                          </button>
                        </div>
                      ) : (
                        <button
                          type="button"
                          onClick={() => setConfirmDeleteNode(true)}
                          className="rounded-md border border-rose-500/30 bg-rose-500/10 px-3 py-1.5 text-xs font-medium text-rose-300 hover:bg-rose-500/20"
                        >
                          Delete {TARGET_BADGE[selected.targetType].label}
                        </button>
                      )}
                    </div>
                  )}
                </div>

                {/* Source dynamic actions editor */}
                {selected.targetType === "source" && (
                  <div className="mt-5 border-t border-slate-800 pt-5">
                    <h3 className="text-sm font-semibold text-white">
                      Source Actions (automatically applied to all Resources and Documents below)
                    </h3>
                    <div className="mt-3 flex flex-wrap gap-2">
                      {selectedContext.source.actions.map((action) => (
                        <span
                          key={action.id}
                          className={`inline-flex items-center gap-1.5 rounded-md border px-2.5 py-1 font-mono text-xs font-semibold ${
                            action.is_global
                              ? "border-sky-500/35 bg-sky-500/10 text-sky-200"
                              : "border-amber-500/30 bg-amber-500/10 text-amber-200"
                          }`}
                        >
                          <span>{action.name}</span>
                          <span className="rounded bg-slate-950/60 px-1 py-0.5 font-sans text-[10px] font-normal text-slate-300">
                            {action.is_global ? "System" : "Custom"}
                          </span>
                          {!action.is_global && (
                            <button
                              type="button"
                              disabled={busyKey === `delete-action:${action.id}`}
                              onClick={() => void handleDeleteSourceAction(action.id, action.name)}
                              title={`Remove Action ${action.name} from this Source only`}
                              className="rounded px-1 opacity-80 hover:bg-slate-900 hover:text-white"
                            >
                              ×
                            </button>
                          )}
                        </span>
                      ))}
                    </div>

                    <form
                      onSubmit={(e) => void handleAddSourceAction(e)}
                      className="mt-3 flex flex-wrap gap-2"
                    >
                      <input
                        type="text"
                        value={newActionName}
                        onChange={(e) => setNewActionName(e.target.value)}
                        placeholder="Add a custom Action (e.g. export, download, mask_pii)"
                        className="min-w-[240px] flex-1 rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-white placeholder-slate-500 outline-none focus:border-indigo-500"
                      />
                      <button
                        type="submit"
                        disabled={!newActionName.trim() || busyKey === "add-action"}
                        className="rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
                      >
                        + Add Action
                      </button>
                    </form>
                  </div>
                )}
              </section>

              {/* Grant creation form */}
              <section className="rounded-2xl border border-slate-800 bg-slate-900/70 p-6">
                <h3 className="text-sm font-semibold text-white">Add Grant at This Level</h3>
                <p className="mt-1 text-xs text-slate-400">
                  Grants at this level ({TARGET_BADGE[selected.targetType].label}) are inherited by
                  all child assets
                </p>

                <form
                  onSubmit={(e) => void handleCreateGrant(e)}
                  className="mt-4 grid gap-3 sm:grid-cols-[1fr_1fr_1.2fr_auto] sm:items-end"
                >
                  <div>
                    <label
                      htmlFor="grant-action"
                      className="block text-xs font-medium text-slate-300"
                    >
                      Action
                    </label>
                    <select
                      id="grant-action"
                      value={grantActionId}
                      onChange={(e) => setGrantActionId(e.target.value)}
                      disabled={selectedContext.source.actions.length === 0}
                      className="mt-1.5 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white outline-none focus:border-indigo-500"
                    >
                      {selectedContext.source.actions.map((action) => (
                        <option key={action.id} value={action.id}>
                          {action.name}
                        </option>
                      ))}
                    </select>
                  </div>

                  <div>
                    <label
                      htmlFor="grant-subject-type"
                      className="block text-xs font-medium text-slate-300"
                    >
                      Subject type
                    </label>
                    <select
                      id="grant-subject-type"
                      value={grantSubjectType}
                      onChange={(e) => setGrantSubjectType(e.target.value as DataSubjectType)}
                      className="mt-1.5 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white outline-none focus:border-indigo-500"
                    >
                      <option value="group">Group</option>
                      <option value="user">User</option>
                      <option value="app">APP</option>
                      <option value="public">Everyone (user:*)</option>
                    </select>
                  </div>

                  <div>
                    <label
                      htmlFor="grant-subject-id"
                      className="block text-xs font-medium text-slate-300"
                    >
                      Subject
                    </label>
                    {grantSubjectType === "public" ? (
                      <div className="mt-1.5 rounded-lg border border-sky-500/30 bg-sky-500/10 px-3 py-2 text-sm text-sky-200">
                        All users (user:*)
                      </div>
                    ) : grantSubjectType === "group" ? (
                      <select
                        id="grant-subject-id"
                        value={grantSubjectId}
                        onChange={(e) => setGrantSubjectId(e.target.value)}
                        disabled={groups.length === 0}
                        className="mt-1.5 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white outline-none focus:border-indigo-500 disabled:opacity-50"
                      >
                        {groups.length === 0 ? (
                          <option value="">No Groups yet</option>
                        ) : (
                          groups.map((group) => (
                            <option key={group.id} value={group.id}>
                              {group.name}
                            </option>
                          ))
                        )}
                      </select>
                    ) : grantSubjectType === "app" ? (
                      <select
                        id="grant-subject-id"
                        value={grantSubjectId}
                        onChange={(e) => setGrantSubjectId(e.target.value)}
                        disabled={apps.length === 0}
                        className="mt-1.5 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white outline-none focus:border-indigo-500 disabled:opacity-50"
                      >
                        {apps.length === 0 ? (
                          <option value="">No APPs yet</option>
                        ) : (
                          apps.map((appItem) => (
                            <option key={appItem.id} value={appItem.id}>
                              {appItem.name}
                            </option>
                          ))
                        )}
                      </select>
                    ) : (
                      <div className="mt-1.5">
                        <UserIdentifierCombobox
                          id="grant-subject-id"
                          token={token}
                          value={grantSubjectId}
                          onChange={setGrantSubjectId}
                          onUnauthorized={onUnauthorized}
                          placeholder="Search platform accounts, or enter an external User ID / Email"
                          actionLabel="Grant to external user"
                        />
                      </div>
                    )}
                  </div>

                  <button
                    type="submit"
                    disabled={
                      busyKey === "create-grant" ||
                      !grantActionId ||
                      (grantSubjectType !== "public" && !grantSubjectId.trim())
                    }
                    className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
                  >
                    {busyKey === "create-grant" ? "Granting..." : "Add grant"}
                  </button>
                </form>

                {/* Direct Grants table */}
                <div className="mt-6">
                  <h4 className="mb-2 text-xs font-semibold uppercase tracking-wider text-slate-400">
                    Direct grants at this level ({grantsData?.direct_grants.length ?? 0})
                  </h4>
                  <div className="overflow-x-auto rounded-xl border border-slate-800">
                    <table className="w-full border-collapse text-left text-sm">
                      <thead>
                        <tr className="border-b border-slate-800 bg-slate-950/70 text-xs text-slate-400">
                          <th className="px-4 py-2.5 font-medium">Action</th>
                          <th className="px-4 py-2.5 font-medium">Subject</th>
                          <th className="px-4 py-2.5 text-right font-medium">Actions</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-800/80">
                        {loadingGrants ? (
                          <tr>
                            <td
                              colSpan={3}
                              className="px-4 py-6 text-center text-xs text-slate-400"
                            >
                              Loading grants...
                            </td>
                          </tr>
                        ) : !grantsData || grantsData.direct_grants.length === 0 ? (
                          <tr>
                            <td
                              colSpan={3}
                              className="px-4 py-6 text-center text-xs text-slate-500"
                            >
                              No direct grants at this level
                            </td>
                          </tr>
                        ) : (
                          grantsData.direct_grants.map((grant) => (
                            <tr key={grant.id} className="bg-slate-950/30">
                              <td className="px-4 py-2.5 font-mono text-xs font-semibold text-amber-200">
                                {grant.action_name}
                              </td>
                              <td className="px-4 py-2.5">
                                <SubjectBadge
                                  subjectType={grant.subject_type}
                                  label={grant.subject_label}
                                  isExternal={grant.subject_is_external}
                                />
                              </td>
                              <td className="px-4 py-2.5 text-right">
                                <button
                                  type="button"
                                  disabled={busyKey === `delete-grant:${grant.id}`}
                                  onClick={() => void handleDeleteGrant(grant.id)}
                                  className="rounded border border-rose-500/30 bg-rose-500/10 px-2.5 py-1 text-xs text-rose-300 hover:bg-rose-500/20 disabled:opacity-50"
                                >
                                  Revoke
                                </button>
                              </td>
                            </tr>
                          ))
                        )}
                      </tbody>
                    </table>
                  </div>
                </div>

                {/* Inherited Grants preview */}
                {selected.targetType !== "source" && (
                  <div className="mt-6">
                    <h4 className="mb-2 text-xs font-semibold uppercase tracking-wider text-slate-400">
                      Grants inherited from parent levels (
                      {grantsData?.inherited_grants.length ?? 0})
                    </h4>
                    <div className="overflow-x-auto rounded-xl border border-slate-800">
                      <table className="w-full border-collapse text-left text-sm">
                        <thead>
                          <tr className="border-b border-slate-800 bg-slate-950/70 text-xs text-slate-400">
                            <th className="px-4 py-2.5 font-medium">Action</th>
                            <th className="px-4 py-2.5 font-medium">Subject</th>
                            <th className="px-4 py-2.5 font-medium">Inherited from</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-800/80">
                          {!grantsData || grantsData.inherited_grants.length === 0 ? (
                            <tr>
                              <td
                                colSpan={3}
                                className="px-4 py-5 text-center text-xs text-slate-500"
                              >
                                No inherited grants from parent levels
                              </td>
                            </tr>
                          ) : (
                            grantsData.inherited_grants.map((grant) => (
                              <tr key={grant.id} className="bg-slate-950/20">
                                <td className="px-4 py-2.5 font-mono text-xs font-semibold text-slate-200">
                                  {grant.action_name}
                                </td>
                                <td className="px-4 py-2.5">
                                  <SubjectBadge
                                    subjectType={grant.subject_type}
                                    label={grant.subject_label}
                                    isExternal={grant.subject_is_external}
                                  />
                                </td>
                                <td className="px-4 py-2.5 text-xs text-slate-400">
                                  <span
                                    className={`mr-1.5 rounded border px-1.5 py-0.5 text-[10px] font-semibold ${TARGET_BADGE[grant.target_type].className}`}
                                  >
                                    {TARGET_BADGE[grant.target_type].label}
                                  </span>
                                  {grant.target_name}
                                </td>
                              </tr>
                            ))
                          )}
                        </tbody>
                      </table>
                    </div>
                  </div>
                )}
              </section>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
