import { type FormEvent, useCallback, useEffect, useMemo, useState } from "react";
import {
  ApiError,
  createDataGrant,
  deleteDataGrant,
  listAppDataGrants,
  type DataGrantItem,
  type DataSourceItem,
  type DataTargetType,
  type User,
} from "@/lib/api";

interface AppDataGrantsPanelProps {
  token: string;
  currentUser: User;
  appId: string;
  appName: string;
  dataSources: DataSourceItem[];
  onUnauthorized: () => void;
  onNotice: (message: string) => void;
  onError: (message: string) => void;
}

const TARGET_BADGE: Record<DataTargetType, { label: string; className: string }> = {
  source: {
    label: "SRC",
    className: "border-indigo-500/40 bg-indigo-500/15 text-indigo-300",
  },
  resource: {
    label: "RES",
    className: "border-sky-500/40 bg-sky-500/15 text-sky-300",
  },
  document: {
    label: "DOC",
    className: "border-amber-500/40 bg-amber-500/15 text-amber-300",
  },
};

export function AppDataGrantsPanel({
  token,
  currentUser,
  appId,
  appName,
  dataSources,
  onUnauthorized,
  onNotice,
  onError,
}: AppDataGrantsPanelProps) {
  const [grants, setGrants] = useState<DataGrantItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [busyKey, setBusyKey] = useState<string | null>(null);

  const ownedSourceIds = useMemo(() => new Set(dataSources.map((s) => s.id)), [dataSources]);

  const [sourceId, setSourceId] = useState("");
  const [resourceId, setResourceId] = useState("");
  const [documentId, setDocumentId] = useState("");
  const [actionId, setActionId] = useState("");

  const loadGrants = useCallback(async () => {
    setLoading(true);
    try {
      const data = await listAppDataGrants(token, appId);
      setGrants(data);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        onUnauthorized();
        return;
      }
      onError(err instanceof Error ? err.message : "Failed to load APP data permissions");
    } finally {
      setLoading(false);
    }
  }, [token, appId, onUnauthorized, onError]);

  useEffect(() => {
    void loadGrants();
  }, [loadGrants]);

  useEffect(() => {
    setSourceId((prev) => (dataSources.some((s) => s.id === prev) ? prev : ""));
  }, [dataSources]);

  const currentSource = useMemo(
    () => dataSources.find((s) => s.id === sourceId) ?? null,
    [dataSources, sourceId],
  );
  const currentResource = useMemo(
    () => currentSource?.resources.find((r) => r.id === resourceId) ?? null,
    [currentSource, resourceId],
  );

  useEffect(() => {
    const actions = currentSource?.actions ?? [];
    setActionId((prev) => (actions.some((a) => a.id === prev) ? prev : ""));
  }, [currentSource]);

  const activeTarget = useMemo<{ type: DataTargetType; id: string } | null>(() => {
    if (documentId && currentResource?.documents.some((d) => d.id === documentId)) {
      return { type: "document", id: documentId };
    }
    if (resourceId && currentResource) {
      return { type: "resource", id: resourceId };
    }
    if (sourceId && currentSource) {
      return { type: "source", id: sourceId };
    }
    return null;
  }, [sourceId, resourceId, documentId, currentSource, currentResource]);

  const handleBind = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!activeTarget || !actionId) {
      return;
    }
    setBusyKey("bind");
    try {
      const created = await createDataGrant(token, {
        target_type: activeTarget.type,
        target_id: activeTarget.id,
        action_id: actionId,
        subject_type: "app",
        subject_id: appId,
      });
      await loadGrants();
      onNotice(`Granted ${created.action_name} to APP "${appName}"`);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        onUnauthorized();
        return;
      }
      onError(err instanceof Error ? err.message : "Failed to set APP data permission");
    } finally {
      setBusyKey(null);
    }
  };

  const handleRevoke = async (grant: DataGrantItem) => {
    setBusyKey(`revoke:${grant.id}`);
    try {
      await deleteDataGrant(token, grant.id);
      setGrants((prev) => prev.filter((g) => g.id !== grant.id));
      onNotice(`Revoked ${grant.action_name} on ${grant.target_name} from APP "${appName}"`);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        onUnauthorized();
        return;
      }
      onError(err instanceof Error ? err.message : "Failed to revoke APP data permission");
    } finally {
      setBusyKey(null);
    }
  };

  return (
    <div className="mt-4 rounded-lg border border-slate-800/90 bg-slate-900/40 p-3.5">
      <div className="mb-2.5 flex items-center justify-between gap-2">
        <div>
          <h4 className="text-xs font-semibold text-fuchsia-200">
            Data Permissions (Source &gt; Resource &gt; Document)
          </h4>
          <p className="text-[11px] text-slate-400">
            Choose which data levels this APP can operate on (grants on a parent level are inherited
            by its children)
          </p>
        </div>
        <span className="rounded-full bg-fuchsia-500/10 px-2 py-0.5 text-[11px] text-fuchsia-200 ring-1 ring-fuchsia-500/20">
          {grants.length} data grant(s)
        </span>
      </div>

      {dataSources.length === 0 ? (
        <p className="text-xs text-slate-500">
          {currentUser.is_admin
            ? "No data Sources yet. Create the data hierarchy under 'Data Permissions' first."
            : "You don't own any data Source, so you cannot add data grants (you can still view this APP's existing data permissions below)."}
        </p>
      ) : (
        <form
          onSubmit={(e) => void handleBind(e)}
          className="grid gap-2 sm:grid-cols-[1fr_1fr_1fr_0.9fr_auto] sm:items-end"
        >
          <select
            aria-label={`${appName} data Source`}
            value={sourceId}
            onChange={(e) => {
              setSourceId(e.target.value);
              setResourceId("");
              setDocumentId("");
            }}
            className="rounded-md border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-white outline-none focus:border-fuchsia-500"
          >
            <option value="">Select Source</option>
            {dataSources.map((src) => (
              <option key={src.id} value={src.id}>
                SRC: {src.name}
              </option>
            ))}
          </select>

          <select
            aria-label={`${appName} data Resource`}
            value={resourceId}
            onChange={(e) => {
              setResourceId(e.target.value);
              setDocumentId("");
            }}
            disabled={!currentSource || currentSource.resources.length === 0}
            className="rounded-md border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-white outline-none focus:border-fuchsia-500 disabled:opacity-50"
          >
            <option value="">(Entire Source)</option>
            {(currentSource?.resources ?? []).map((res) => (
              <option key={res.id} value={res.id}>
                RES: {res.name}
              </option>
            ))}
          </select>

          <select
            aria-label={`${appName} data Document`}
            value={documentId}
            onChange={(e) => setDocumentId(e.target.value)}
            disabled={!currentResource || currentResource.documents.length === 0}
            className="rounded-md border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-white outline-none focus:border-fuchsia-500 disabled:opacity-50"
          >
            <option value="">(Entire Resource)</option>
            {(currentResource?.documents ?? []).map((doc) => (
              <option key={doc.id} value={doc.id}>
                DOC: {doc.name}
              </option>
            ))}
          </select>

          <select
            aria-label={`${appName} data Action`}
            value={actionId}
            onChange={(e) => setActionId(e.target.value)}
            disabled={!currentSource || currentSource.actions.length === 0}
            className="rounded-md border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-white outline-none focus:border-fuchsia-500 disabled:opacity-50"
          >
            <option value="">
              {currentSource && currentSource.actions.length === 0 ? "No Actions" : "Select Action"}
            </option>
            {(currentSource?.actions ?? []).map((act) => (
              <option key={act.id} value={act.id}>
                {act.name}
              </option>
            ))}
          </select>

          <button
            type="submit"
            disabled={busyKey === "bind" || !activeTarget || !actionId}
            className="rounded-md bg-fuchsia-600 px-3 py-1.5 text-xs font-medium text-white transition hover:bg-fuchsia-500 disabled:opacity-50"
          >
            {busyKey === "bind" ? "Binding..." : "+ Bind data"}
          </button>
        </form>
      )}

      {currentSource && currentSource.actions.length === 0 && (
        <p className="mt-2 text-xs text-amber-300">
          Source "{currentSource.name}" has no Actions, so it cannot be bound. Add Actions to it
          under "Data Permissions" first.
        </p>
      )}

      {loading ? (
        <p className="mt-2.5 text-xs text-slate-500">Loading data permissions...</p>
      ) : grants.length === 0 ? (
        <p className="mt-2.5 text-xs text-slate-500">This APP has no data permissions yet.</p>
      ) : (
        <div className="mt-3 divide-y divide-slate-800/70 rounded-md border border-slate-800">
          {grants.map((grant) => (
            <div
              key={grant.id}
              className="flex flex-wrap items-center justify-between gap-2 bg-slate-950/40 px-3 py-1.5 text-xs"
            >
              <div className="flex flex-wrap items-center gap-2">
                <span
                  className={`rounded border px-1.5 py-0.5 text-[10px] font-semibold ${TARGET_BADGE[grant.target_type].className}`}
                >
                  {TARGET_BADGE[grant.target_type].label}
                </span>
                <span className="text-slate-200">{grant.target_name}</span>
                <span className="rounded border border-amber-500/30 bg-amber-500/10 px-2 py-0.5 font-mono text-[11px] font-semibold text-amber-200">
                  {grant.action_name}
                </span>
              </div>
              {currentUser.is_admin || ownedSourceIds.has(grant.source_id) ? (
                <button
                  type="button"
                  disabled={busyKey === `revoke:${grant.id}`}
                  onClick={() => void handleRevoke(grant)}
                  className="rounded px-2 py-0.5 text-[11px] text-rose-300 hover:bg-rose-500/15 disabled:opacity-50"
                >
                  Revoke
                </button>
              ) : (
                <span className="text-[11px] text-slate-500">Managed by Source Owner</span>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
