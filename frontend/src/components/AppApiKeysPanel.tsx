import { type FormEvent, useCallback, useEffect, useState } from "react";
import {
  ApiError,
  createAppApiKey,
  listAppApiKeys,
  revokeAppApiKey,
  type AppApiKeyCreateResponse,
  type AppApiKeyItem,
} from "@/lib/api";

interface AppApiKeysPanelProps {
  token: string;
  appId: string;
  appName: string;
  onUnauthorized: () => void;
  onNotice: (message: string) => void;
  onError: (message: string) => void;
}

function formatDateTime(iso: string | null): string {
  if (!iso) {
    return "—";
  }
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) {
    return iso;
  }
  return date.toLocaleString("en-US", {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function isExpired(expiresAt: string | null): boolean {
  if (!expiresAt) {
    return false;
  }
  const ts = Date.parse(expiresAt);
  return !Number.isNaN(ts) && ts <= Date.now();
}

export function AppApiKeysPanel({
  token,
  appId,
  appName,
  onUnauthorized,
  onNotice,
  onError,
}: AppApiKeysPanelProps) {
  const [keys, setKeys] = useState<AppApiKeyItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [newKeyName, setNewKeyName] = useState("");
  const [expiresInDays, setExpiresInDays] = useState<string>("");
  const [busyKey, setBusyKey] = useState<string | null>(null);
  const [confirmRevokeId, setConfirmRevokeId] = useState<string | null>(null);
  const [newlyCreatedKey, setNewlyCreatedKey] = useState<AppApiKeyCreateResponse | null>(null);
  const [copied, setCopied] = useState(false);

  const loadKeys = useCallback(async () => {
    setLoading(true);
    try {
      const data = await listAppApiKeys(token, appId);
      setKeys(data);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        onUnauthorized();
        return;
      }
      onError(err instanceof Error ? err.message : "Failed to load APP API Keys");
    } finally {
      setLoading(false);
    }
  }, [token, appId, onUnauthorized, onError]);

  useEffect(() => {
    void loadKeys();
  }, [loadKeys]);

  const handleCreate = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const cleaned = newKeyName.trim();
    if (!cleaned) {
      return;
    }
    setBusyKey("create");
    setCopied(false);
    try {
      const parsedDays = expiresInDays ? Number(expiresInDays) : null;
      const created = await createAppApiKey(token, appId, cleaned, parsedDays);
      setKeys((prev) => [created, ...prev]);
      setNewlyCreatedKey(created);
      setNewKeyName("");
      setExpiresInDays("");
      onNotice(`Generated API Key "${created.name}" for APP "${appName}" (copy and save it now)`);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        onUnauthorized();
        return;
      }
      onError(err instanceof Error ? err.message : "Failed to generate API Key");
    } finally {
      setBusyKey(null);
    }
  };

  const handleRevoke = async (target: AppApiKeyItem) => {
    setBusyKey(`revoke:${target.id}`);
    try {
      await revokeAppApiKey(token, appId, target.id);
      setKeys((prev) => prev.filter((k) => k.id !== target.id));
      if (newlyCreatedKey?.id === target.id) {
        setNewlyCreatedKey(null);
      }
      setConfirmRevokeId(null);
      onNotice(`Revoked API Key "${target.name}" of APP "${appName}"`);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        onUnauthorized();
        return;
      }
      onError(err instanceof Error ? err.message : "Failed to revoke API Key");
    } finally {
      setBusyKey(null);
    }
  };

  const handleCopy = async (rawKey: string) => {
    try {
      await navigator.clipboard.writeText(rawKey);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 2000);
    } catch {
      onError("Cannot write to clipboard; please select and copy manually");
    }
  };

  return (
    <div className="mt-4 rounded-lg border border-slate-800/90 bg-slate-900/40 p-3.5">
      <div className="mb-2.5 flex items-center justify-between gap-2">
        <div>
          <h4 className="text-xs font-semibold text-cyan-200">
            API Keys (used by this APP to authenticate Data / PDP API calls)
          </h4>
          <p className="text-[11px] text-slate-400">
            Send the <code className="text-slate-300">X-API-Key: &lt;key&gt;</code> header to access{" "}
            <code className="text-slate-300">/api/v1/data/*</code> and{" "}
            <code className="text-slate-300">/api/v1/pdp/*</code>; operations are enforced by
            SpiceDB data permissions
          </p>
        </div>
        <span className="rounded-full bg-cyan-500/10 px-2 py-0.5 text-[11px] text-cyan-200 ring-1 ring-cyan-500/20">
          {keys.length} key(s)
        </span>
      </div>

      <form
        onSubmit={(e) => void handleCreate(e)}
        className="grid gap-2 sm:grid-cols-[1.4fr_0.9fr_auto] sm:items-end"
      >
        <input
          type="text"
          aria-label={`${appName} API Key name`}
          required
          minLength={1}
          maxLength={100}
          value={newKeyName}
          onChange={(e) => setNewKeyName(e.target.value)}
          placeholder="Enter a name describing the key's purpose (e.g. prod-etl-worker)"
          className="rounded-md border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-white placeholder-slate-500 outline-none focus:border-cyan-500"
        />

        <select
          aria-label={`${appName} API Key expiration`}
          value={expiresInDays}
          onChange={(e) => setExpiresInDays(e.target.value)}
          className="rounded-md border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-white outline-none focus:border-cyan-500"
        >
          <option value="">Never expires</option>
          <option value="30">Expires in 30 days</option>
          <option value="90">Expires in 90 days</option>
          <option value="365">Expires in 365 days</option>
        </select>

        <button
          type="submit"
          disabled={busyKey === "create" || !newKeyName.trim()}
          className="rounded-md bg-cyan-600 px-3 py-1.5 text-xs font-medium text-white transition hover:bg-cyan-500 disabled:opacity-50"
        >
          {busyKey === "create" ? "Generating..." : "+ Generate API Key"}
        </button>
      </form>

      {newlyCreatedKey && (
        <div className="mt-3 rounded-lg border border-amber-500/40 bg-amber-500/10 p-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <p className="text-xs font-semibold text-amber-200">
              New API Key "{newlyCreatedKey.name}" — it will only be shown once, so store it safely!
            </p>
            <button
              type="button"
              onClick={() => setNewlyCreatedKey(null)}
              className="text-[11px] text-amber-300/80 hover:text-amber-100"
            >
              Close
            </button>
          </div>
          <div className="mt-2 flex flex-wrap items-center gap-2">
            <code className="min-w-0 flex-1 overflow-x-auto rounded border border-amber-500/30 bg-slate-950 px-2.5 py-1.5 font-mono text-xs text-amber-100">
              {newlyCreatedKey.api_key}
            </code>
            <button
              type="button"
              onClick={() => void handleCopy(newlyCreatedKey.api_key)}
              className="shrink-0 rounded-md bg-amber-600 px-3 py-1.5 text-xs font-medium text-white transition hover:bg-amber-500"
            >
              {copied ? "Copied!" : "Copy key"}
            </button>
          </div>
          <p className="mt-2 font-mono text-[11px] text-slate-300">
            curl -H &quot;X-API-Key: {newlyCreatedKey.api_key}&quot;
            http://localhost:8000/api/v1/data/sources
          </p>
        </div>
      )}

      {loading ? (
        <p className="mt-2.5 text-xs text-slate-500">Loading API Keys...</p>
      ) : keys.length === 0 ? (
        <p className="mt-2.5 text-xs text-slate-500">This APP has no API Keys yet.</p>
      ) : (
        <div className="mt-3 divide-y divide-slate-800/70 rounded-md border border-slate-800">
          {keys.map((key) => {
            const expired = isExpired(key.expires_at);
            const isConfirming = confirmRevokeId === key.id;
            const isRevoking = busyKey === `revoke:${key.id}`;

            return (
              <div
                key={key.id}
                className="flex flex-wrap items-center justify-between gap-2 bg-slate-950/40 px-3 py-2 text-xs"
              >
                <div className="min-w-0 space-y-0.5">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-medium text-white">{key.name}</span>
                    <code className="rounded bg-slate-900 px-1.5 py-0.5 font-mono text-[11px] text-cyan-200 ring-1 ring-slate-800">
                      {key.key_prefix}...
                    </code>
                    {expired ? (
                      <span className="rounded-full bg-rose-500/15 px-2 py-0.5 text-[10px] font-medium text-rose-300 ring-1 ring-rose-500/30">
                        Expired
                      </span>
                    ) : (
                      <span className="rounded-full bg-emerald-500/15 px-2 py-0.5 text-[10px] font-medium text-emerald-300 ring-1 ring-emerald-500/30">
                        Active
                      </span>
                    )}
                  </div>
                  <p className="text-[11px] text-slate-500">
                    Created {formatDateTime(key.created_at)}
                    {key.expires_at
                      ? ` · Expires: ${formatDateTime(key.expires_at)}`
                      : " · Never expires"}
                    {key.last_used_at
                      ? ` · Last used: ${formatDateTime(key.last_used_at)}`
                      : " · Never used"}
                  </p>
                </div>

                <div>
                  {isConfirming ? (
                    <div className="inline-flex items-center gap-1.5">
                      <button
                        type="button"
                        disabled={isRevoking}
                        onClick={() => void handleRevoke(key)}
                        className="rounded bg-rose-600 px-2 py-0.5 text-[11px] font-medium text-white hover:bg-rose-500 disabled:opacity-50"
                      >
                        {isRevoking ? "Revoking..." : "Confirm revoke"}
                      </button>
                      <button
                        type="button"
                        disabled={isRevoking}
                        onClick={() => setConfirmRevokeId(null)}
                        className="rounded border border-slate-700 bg-slate-800 px-2 py-0.5 text-[11px] text-slate-300 hover:bg-slate-700"
                      >
                        Cancel
                      </button>
                    </div>
                  ) : (
                    <button
                      type="button"
                      onClick={() => setConfirmRevokeId(key.id)}
                      className="rounded px-2 py-0.5 text-[11px] text-rose-300 hover:bg-rose-500/15"
                    >
                      Revoke
                    </button>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
