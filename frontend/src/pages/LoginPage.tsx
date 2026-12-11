import { useState } from "react";
import type { FormEvent } from "react";
import { Navigate, useLocation } from "react-router-dom";
import { ErrorMessage } from "@/components/ErrorMessage";
import { Spinner } from "@/components/Spinner";
import { useAuthStatus, useLogin, useSetup } from "@/auth/useAuth";

const field =
  "w-full rounded-md border border-slate-300 bg-white px-3 py-2 dark:border-slate-700 dark:bg-slate-900";

/** Sign-in form, or the one-time "create the admin account" form on a fresh install. */
export function LoginPage() {
  const status = useAuthStatus();
  const login = useLogin();
  const setup = useSetup();
  const location = useLocation();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [setupToken, setSetupToken] = useState("");

  if (status.isPending) return <Spinner />;
  const from = (location.state as { from?: string } | null)?.from ?? "/";
  if (status.data?.authenticated) return <Navigate to={from} replace />;

  const mode = status.data?.mode;
  if (mode === "proxy") {
    return (
      <Centered title="Sign-in is handled by your reverse proxy">
        <p className="text-sm text-slate-600 dark:text-slate-400">
          LumTracker did not receive an authenticated user from the proxy. Open it through the
          proxy&apos;s address, or ask an administrator.
        </p>
      </Centered>
    );
  }

  const creating = status.data?.setup_required === true;
  const mutation = creating ? setup : login;

  function submit(e: FormEvent) {
    e.preventDefault();
    if (creating) {
      setup.mutate({ username, password, setup_token: setupToken || null });
    } else {
      login.mutate({ username, password });
    }
  }

  return (
    <Centered title={creating ? "Welcome to LumTracker" : "Sign in"}>
      {creating && (
        <p className="mb-4 text-sm text-slate-600 dark:text-slate-400">
          Create the administrator account to get started.
        </p>
      )}
      <form onSubmit={submit} className="space-y-4">
        <label className="block text-sm font-medium">
          Username
          <input
            className={`${field} mt-1`}
            value={username}
            onChange={(e) => setUsername(e.target.value)}
            autoComplete="username"
            required
            autoFocus
          />
        </label>
        <label className="block text-sm font-medium">
          Password
          <input
            className={`${field} mt-1`}
            type="password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            autoComplete={creating ? "new-password" : "current-password"}
            required
          />
        </label>
        {creating && (
          <label className="block text-sm font-medium">
            Setup token <span className="font-normal text-slate-500">(if one is configured)</span>
            <input
              className={`${field} mt-1`}
              value={setupToken}
              onChange={(e) => setSetupToken(e.target.value)}
              autoComplete="off"
            />
          </label>
        )}
        {mutation.isError && <ErrorMessage error={mutation.error} />}
        <button
          type="submit"
          disabled={mutation.isPending}
          className="w-full rounded-md bg-brand-600 px-4 py-2 font-medium text-white hover:bg-brand-700 disabled:opacity-60"
        >
          {mutation.isPending ? "Please wait…" : creating ? "Create account" : "Sign in"}
        </button>
      </form>
    </Centered>
  );
}

function Centered({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <main className="flex min-h-dvh items-center justify-center p-4">
      <div className="w-full max-w-sm rounded-xl border border-slate-200 bg-white p-6 shadow-sm dark:border-slate-800 dark:bg-slate-900">
        <h1 className="mb-4 text-xl font-semibold">{title}</h1>
        {children}
      </div>
    </main>
  );
}
