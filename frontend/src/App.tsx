import { useCallback, useEffect, useState } from "react";
import { AppManagement } from "@/components/AppManagement";
import { DataManagement } from "@/components/DataManagement";
import { GroupManagement } from "@/components/GroupManagement";
import { LoginForm } from "@/components/LoginForm";
import { PermissionTester } from "@/components/PermissionTester";
import { UserManagement } from "@/components/UserManagement";
import {
  clearStoredToken,
  fetchCurrentUser,
  fetchHealth,
  getStoredToken,
  setStoredToken,
  type HealthResponse,
  type LoginResponse,
  type User,
} from "@/lib/api";

type ActiveTab = "apps" | "data" | "groups" | "users" | "pdp-test";

function ServicePill({ label, ok }: { label: string; ok: boolean }) {
  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-xs font-medium ${
        ok
          ? "bg-emerald-500/15 text-emerald-300 ring-1 ring-emerald-500/30"
          : "bg-rose-500/15 text-rose-300 ring-1 ring-rose-500/30"
      }`}
    >
      <span className={`h-1.5 w-1.5 rounded-full ${ok ? "bg-emerald-400" : "bg-rose-400"}`} />
      {label}
    </span>
  );
}

export default function App() {
  const [token, setToken] = useState<string | null>(() => getStoredToken());
  const [currentUser, setCurrentUser] = useState<User | null>(null);
  const [authChecking, setAuthChecking] = useState<boolean>(() => Boolean(getStoredToken()));
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [activeTab, setActiveTab] = useState<ActiveTab>("apps");

  const handleLogout = useCallback(() => {
    clearStoredToken();
    setToken(null);
    setCurrentUser(null);
    setActiveTab("apps");
  }, []);

  const handleLoginSuccess = useCallback((response: LoginResponse) => {
    setStoredToken(response.access_token);
    setToken(response.access_token);
    setCurrentUser(response.user);
    setActiveTab("apps");
    setAuthChecking(false);
  }, []);

  useEffect(() => {
    if (!token || currentUser) {
      return;
    }

    let active = true;
    void fetchCurrentUser(token)
      .then((user) => {
        if (active) {
          setCurrentUser(user);
        }
      })
      .catch(() => {
        if (active) {
          handleLogout();
        }
      })
      .finally(() => {
        if (active) {
          setAuthChecking(false);
        }
      });

    return () => {
      active = false;
    };
  }, [token, currentUser, handleLogout]);

  useEffect(() => {
    if (!currentUser) {
      return;
    }
    let active = true;
    void fetchHealth()
      .then((data) => {
        if (active) {
          setHealth(data);
        }
      })
      .catch(() => {
        if (active) {
          setHealth(null);
        }
      });
    return () => {
      active = false;
    };
  }, [currentUser]);

  if (authChecking) {
    return (
      <main className="flex min-h-screen items-center justify-center text-sm text-slate-400">
        驗證登入狀態中...
      </main>
    );
  }

  if (!token || !currentUser) {
    return <LoginForm onSuccess={handleLoginSuccess} />;
  }

  const effectiveTab: ActiveTab =
    !currentUser.is_admin && (activeTab === "groups" || activeTab === "users")
      ? "apps"
      : activeTab;

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100">
      <header className="border-b border-slate-800 bg-slate-900/70 backdrop-blur">
        <div className="mx-auto flex max-w-5xl flex-wrap items-center justify-between gap-4 px-6 py-4">
          <div className="flex items-center gap-3">
            <div>
              <p className="text-[11px] font-semibold uppercase tracking-wider text-indigo-400">
                Centralized Data Platform
              </p>
              <h1 className="text-lg font-bold text-white">PDP 權限管理系統</h1>
            </div>
            {health && (
              <div className="hidden items-center gap-2 border-l border-slate-800 pl-3 sm:flex">
                <ServicePill label="PostgreSQL" ok={health.postgres.ok} />
                <ServicePill label="SpiceDB" ok={health.spicedb.ok} />
              </div>
            )}
          </div>

          <div className="flex items-center gap-3">
            <span className="flex items-center gap-2 text-sm text-slate-300">
              <span>
                登入中：<strong className="font-semibold text-white">{currentUser.username}</strong>
              </span>
              {currentUser.is_admin ? (
                <span className="rounded-full bg-amber-500/15 px-2 py-0.5 text-[11px] font-semibold text-amber-300 ring-1 ring-amber-500/30">
                  Admin
                </span>
              ) : (
                <span className="rounded-full bg-slate-800 px-2 py-0.5 text-[11px] font-medium text-slate-300 ring-1 ring-slate-700">
                  Owner
                </span>
              )}
            </span>
            <button
              type="button"
              onClick={handleLogout}
              className="rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs font-medium text-slate-200 transition hover:bg-slate-700"
            >
              登出
            </button>
          </div>
        </div>

        <nav className="mx-auto flex max-w-5xl gap-1 px-6">
          <button
            type="button"
            onClick={() => setActiveTab("apps")}
            className={`border-b-2 px-4 py-2.5 text-sm font-medium transition ${
              effectiveTab === "apps"
                ? "border-indigo-500 text-white"
                : "border-transparent text-slate-400 hover:text-slate-200"
            }`}
          >
            APP 設定
          </button>
          <button
            type="button"
            onClick={() => setActiveTab("data")}
            className={`border-b-2 px-4 py-2.5 text-sm font-medium transition ${
              effectiveTab === "data"
                ? "border-indigo-500 text-white"
                : "border-transparent text-slate-400 hover:text-slate-200"
            }`}
          >
            資料權限
          </button>
          {currentUser.is_admin && (
            <>
              <button
                type="button"
                onClick={() => setActiveTab("groups")}
                className={`border-b-2 px-4 py-2.5 text-sm font-medium transition ${
                  effectiveTab === "groups"
                    ? "border-indigo-500 text-white"
                    : "border-transparent text-slate-400 hover:text-slate-200"
                }`}
              >
                群組設定
              </button>
              <button
                type="button"
                onClick={() => setActiveTab("users")}
                className={`border-b-2 px-4 py-2.5 text-sm font-medium transition ${
                  effectiveTab === "users"
                    ? "border-indigo-500 text-white"
                    : "border-transparent text-slate-400 hover:text-slate-200"
                }`}
              >
                使用者管理
              </button>
            </>
          )}
          <button
            type="button"
            onClick={() => setActiveTab("pdp-test")}
            className={`border-b-2 px-4 py-2.5 text-sm font-medium transition ${
              effectiveTab === "pdp-test"
                ? "border-indigo-500 text-white"
                : "border-transparent text-slate-400 hover:text-slate-200"
            }`}
          >
            權限測試
          </button>
        </nav>
      </header>

      <main className="mx-auto max-w-5xl px-6 py-8">
        {effectiveTab === "apps" ? (
          <AppManagement
            token={token}
            currentUser={currentUser}
            onUnauthorized={handleLogout}
          />
        ) : effectiveTab === "data" ? (
          <DataManagement
            token={token}
            currentUser={currentUser}
            onUnauthorized={handleLogout}
          />
        ) : effectiveTab === "groups" ? (
          <GroupManagement token={token} onUnauthorized={handleLogout} />
        ) : effectiveTab === "users" ? (
          <UserManagement
            token={token}
            currentUser={currentUser}
            onUnauthorized={handleLogout}
          />
        ) : (
          <PermissionTester
            token={token}
            currentUser={currentUser}
            onUnauthorized={handleLogout}
          />
        )}
      </main>
    </div>
  );
}
