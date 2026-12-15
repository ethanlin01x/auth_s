import { useCallback, useEffect, useState } from "react";
import { AppPermissionTester } from "@/components/AppPermissionTester";
import { DataInventoryTester } from "@/components/DataInventoryTester";
import { DataObjectPermissionTester } from "@/components/DataObjectPermissionTester";
import {
  ApiError,
  listApps,
  listDataSources,
  type AppItem,
  type DataSourceItem,
  type User,
} from "@/lib/api";

interface PermissionTesterProps {
  token: string;
  currentUser: User;
  onUnauthorized: () => void;
}

type TesterTab = "app" | "data-object" | "data-list";

const TAB_DESCRIPTIONS: Record<TesterTab, string> = {
  app: "Look up which feature Actions a user has in a given APP",
  "data-object":
    "Look up Actions allowed on a single Source / Resource / Document and test the Check API",
  "data-list": "Inventory all accessible data assets at once via SpiceDB LookupResources",
};

export function PermissionTester({ token, currentUser, onUnauthorized }: PermissionTesterProps) {
  const [activeTab, setActiveTab] = useState<TesterTab>("data-object");
  const [appOptions, setAppOptions] = useState<AppItem[]>([]);
  const [sourceOptions, setSourceOptions] = useState<DataSourceItem[]>([]);
  const [loadingOptions, setLoadingOptions] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const loadSharedOptions = useCallback(async () => {
    setLoadingOptions(true);
    setError(null);
    try {
      const [appsData, sourcesData] = await Promise.all([listApps(token), listDataSources(token)]);
      setAppOptions(appsData);
      setSourceOptions(sourcesData);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        onUnauthorized();
        return;
      }
      setError(err instanceof Error ? err.message : "Failed to load APPs and data");
    } finally {
      setLoadingOptions(false);
    }
  }, [token, onUnauthorized]);

  useEffect(() => {
    void loadSharedOptions();
  }, [loadSharedOptions]);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-800 bg-slate-900/60 px-4 py-3">
        <div className="inline-flex flex-wrap rounded-lg border border-slate-800 bg-slate-950 p-1">
          <button
            type="button"
            onClick={() => setActiveTab("app")}
            className={`rounded-md px-3.5 py-1.5 text-xs font-medium transition ${
              activeTab === "app"
                ? "bg-indigo-600 text-white"
                : "text-slate-400 hover:text-slate-200"
            }`}
          >
            APP Feature Permissions
          </button>
          <button
            type="button"
            onClick={() => setActiveTab("data-object")}
            className={`rounded-md px-3.5 py-1.5 text-xs font-medium transition ${
              activeTab === "data-object"
                ? "bg-indigo-600 text-white"
                : "text-slate-400 hover:text-slate-200"
            }`}
          >
            Data Permissions (Single Object / Check)
          </button>
          <button
            type="button"
            onClick={() => setActiveTab("data-list")}
            className={`rounded-md px-3.5 py-1.5 text-xs font-medium transition ${
              activeTab === "data-list"
                ? "bg-indigo-600 text-white"
                : "text-slate-400 hover:text-slate-200"
            }`}
          >
            Data Permissions (Accessible List)
          </button>
        </div>

        <div className="flex items-center gap-3">
          <p className="hidden text-xs text-slate-400 xl:block">{TAB_DESCRIPTIONS[activeTab]}</p>
          <button
            type="button"
            disabled={loadingOptions}
            onClick={() => void loadSharedOptions()}
            className="rounded-md border border-slate-700 bg-slate-800 px-2.5 py-1 text-xs text-slate-300 transition hover:bg-slate-700 disabled:opacity-50"
          >
            {loadingOptions ? "Syncing..." : "Reload options"}
          </button>
        </div>
      </div>

      {!currentUser.is_admin && (
        <div className="rounded-xl border border-indigo-500/30 bg-indigo-500/10 px-4 py-2.5 text-xs text-indigo-200">
          Viewing as Owner: permission testing is limited to APPs ({appOptions.length}) and data
          Sources ({sourceOptions.length}) that you own.
        </div>
      )}

      {error && (
        <div className="rounded-xl border border-rose-500/30 bg-rose-500/10 px-4 py-3 text-sm text-rose-200">
          {error}
        </div>
      )}

      {activeTab === "app" ? (
        <AppPermissionTester
          token={token}
          currentUser={currentUser}
          appOptions={appOptions}
          onUnauthorized={onUnauthorized}
        />
      ) : activeTab === "data-object" ? (
        <DataObjectPermissionTester
          token={token}
          currentUser={currentUser}
          sourceOptions={sourceOptions}
          appOptions={appOptions}
          onUnauthorized={onUnauthorized}
        />
      ) : (
        <DataInventoryTester
          token={token}
          currentUser={currentUser}
          sourceOptions={sourceOptions}
          appOptions={appOptions}
          onUnauthorized={onUnauthorized}
        />
      )}
    </div>
  );
}
