import { type FormEvent, useEffect, useState } from "react";
import {
  ApiError,
  fetchAuthProviders,
  login,
  SSO_LOGIN_PATH,
  type AuthProviders,
  type LoginResponse,
} from "@/lib/api";

interface LoginFormProps {
  onSuccess: (response: LoginResponse) => void;
  initialError?: string | null;
}

export function LoginForm({ onSuccess, initialError = null }: LoginFormProps) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(initialError);
  const [providers, setProviders] = useState<AuthProviders | null>(null);

  useEffect(() => {
    let active = true;
    void fetchAuthProviders()
      .then((data) => {
        if (active) {
          setProviders(data);
        }
      })
      .catch(() => {
        // Password login still works without the provider list
      });
    return () => {
      active = false;
    };
  }, []);

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setError(null);
    setSubmitting(true);

    try {
      const result = await login(username.trim(), password);
      onSuccess(result);
    } catch (err) {
      if (err instanceof ApiError) {
        setError(err.message);
      } else {
        setError("Cannot reach the backend server. Please make sure the backend is running");
      }
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <main className="mx-auto flex min-h-screen max-w-md flex-col justify-center px-6 py-12">
      <div className="rounded-2xl border border-slate-800 bg-slate-900/80 p-8 shadow-2xl">
        <div className="mb-6">
          <p className="text-xs font-semibold uppercase tracking-wider text-indigo-400">
            Centralized Data Platform
          </p>
          <h1 className="mt-1 text-2xl font-bold text-white">PDP Permission Management</h1>
          <p className="mt-1.5 text-sm text-slate-400">
            Sign in to the admin console with your username and password
            {providers?.sso ? ` or ${providers.sso_provider_name}` : ""}
          </p>
        </div>

        <form onSubmit={(e) => void handleSubmit(e)} className="space-y-4">
          <div>
            <label htmlFor="login-username" className="block text-sm font-medium text-slate-300">
              Username
            </label>
            <input
              id="login-username"
              type="text"
              autoComplete="username"
              required
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              placeholder="Enter username"
              className="mt-1.5 w-full rounded-lg border border-slate-700 bg-slate-950 px-3.5 py-2.5 text-sm text-white placeholder-slate-500 outline-none transition focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/20"
            />
          </div>

          <div>
            <label htmlFor="login-password" className="block text-sm font-medium text-slate-300">
              Password
            </label>
            <input
              id="login-password"
              type="password"
              autoComplete="current-password"
              required
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="Enter password"
              className="mt-1.5 w-full rounded-lg border border-slate-700 bg-slate-950 px-3.5 py-2.5 text-sm text-white placeholder-slate-500 outline-none transition focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/20"
            />
          </div>

          {error && (
            <div className="rounded-lg border border-rose-500/30 bg-rose-500/10 px-3.5 py-2.5 text-sm text-rose-200">
              {error}
            </div>
          )}

          <button
            type="submit"
            disabled={submitting}
            className="w-full rounded-lg bg-indigo-600 px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-indigo-500 disabled:cursor-not-allowed disabled:opacity-60"
          >
            {submitting ? "Signing in..." : "Sign in"}
          </button>
        </form>

        {providers?.sso && (
          <>
            <div className="my-5 flex items-center gap-3 text-xs text-slate-500">
              <span className="h-px flex-1 bg-slate-800" />
              or
              <span className="h-px flex-1 bg-slate-800" />
            </div>
            <a
              href={SSO_LOGIN_PATH}
              className="block w-full rounded-lg border border-slate-700 bg-slate-950 px-4 py-2.5 text-center text-sm font-semibold text-slate-100 transition hover:border-indigo-500 hover:bg-slate-900"
            >
              Sign in with {providers.sso_provider_name}
            </a>
          </>
        )}
      </div>
    </main>
  );
}
