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
  app: "查詢使用者在指定 APP 擁有哪些功能 Action",
  "data-object": "查詢對單一 Source / Resource / Document 可執行的 Actions 與 Check API 測試",
  "data-list": "透過 SpiceDB LookupResources 一次盤點可存取的所有資料資產",
};

export function PermissionTester({
  token,
  currentUser,
  onUnauthorized,
}: PermissionTesterProps) {
  const [activeTab, setActiveTab] = useState<TesterTab>("data-object");
  const [appOptions, setAppOptions] = useState<AppItem[]>([]);
  const [sourceOptions, setSourceOptions] = useState<DataSourceItem[]>([]);
  const [loadingOptions, setLoadingOptions] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const loadSharedOptions = useCallback(async () => {
    setLoadingOptions(true);
    setError(null);
    try {
      const [appsData, sourcesData] = await Promise.all([
        listApps(token),
        listDataSources(token),
      ]);
      setAppOptions(appsData);
      setSourceOptions(sourcesData);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        onUnauthorized();
        return;
      }
      setError(err instanceof Error ? err.message : "無法載入 APP 與資料清單");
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
            APP 功能權限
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
            資料權限（單一 Object / Check）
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
            資料權限（可存取清單 List）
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
            {loadingOptions ? "同步中..." : "重整選項"}
          </button>
        </div>
      </div>

      {!currentUser.is_admin && (
        <div className="rounded-xl border border-indigo-500/30 bg-indigo-500/10 px-4 py-2.5 text-xs text-indigo-200">
          目前以 Owner 身分檢視：權限測試僅開放查詢您擔任 Owner 的 APP（{appOptions.length} 個）與資料 Source（
          {sourceOptions.length} 個）。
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
