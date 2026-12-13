import { FormSheet } from "@/components/FormSheet";
import { useState } from "react";
import { useAuthStatus } from "@/auth/useAuth";
import { ErrorMessage } from "@/components/ErrorMessage";
import { Spinner } from "@/components/Spinner";
import { InstanceCard } from "@/features/integrations/InstanceCard";
import { InstanceForm } from "@/features/integrations/InstanceForm";
import {
  useConnectors,
  useCreateInstance,
  useInstances,
  useUpdateInstance,
  type Instance,
} from "@/features/integrations/api";

/** Settings > Integrations (administrators only). */
export function IntegrationsPage() {
  const auth = useAuthStatus();
  if (auth.isPending) return <Spinner label="Loading…" />;
  if (!auth.data?.user?.is_admin) {
    return (
      <p role="alert" className="text-slate-600 dark:text-slate-400">
        Administrator access is required to manage integrations.
      </p>
    );
  }
  return <Manager />;
}

function Manager() {
  const connectors = useConnectors();
  const instances = useInstances();
  const create = useCreateInstance();
  const update = useUpdateInstance();
  const [mode, setMode] = useState<"list" | "add" | { edit: Instance }>("list");
  const [secretFor, setSecretFor] = useState<Instance | null>(null);

  if (connectors.isPending || instances.isPending)
    return <Spinner label="Loading integrations…" />;
  if (connectors.isError || instances.isError)
    return <ErrorMessage error={connectors.error ?? instances.error} />;

  const none = connectors.data.length === 0;
  return (
    <section className="space-y-4">
      <div className="flex items-center gap-3">
        <h2 className="text-xl font-semibold">Integrations</h2>
        {mode === "list" && !none && (
          <button
            type="button"
            onClick={() => setMode("add")}
            className="ml-auto rounded-md bg-brand-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-brand-700"
          >
            Add integration
          </button>
        )}
      </div>

      {secretFor?.webhook_secret && (
        <div
          role="status"
          className="rounded-md bg-amber-50 p-3 text-sm dark:bg-amber-950"
        >
          <p className="font-medium">
            Webhook secret for {secretFor.name} (shown once, copy it now)
          </p>
          <p>
            URL: <code>{secretFor.webhook_path}</code>
          </p>
          <p>
            Secret: <code>{secretFor.webhook_secret}</code>
          </p>
          <p className="text-slate-600 dark:text-slate-400">
            Send it as the <code>X-Webhook-Secret</code> header (or{" "}
            <code>?token=</code>).
          </p>
          <button
            type="button"
            className="mt-1 underline"
            onClick={() => setSecretFor(null)}
          >
            Dismiss
          </button>
        </div>
      )}

      {mode === "add" && (
        <FormSheet title="Add connector" onClose={() => setMode("list")}>
          <InstanceForm
            connectors={connectors.data}
            pending={create.isPending}
            error={create.error}
            onCancel={() => setMode("list")}
            onSubmit={(body) =>
              create.mutate(body, {
                onSuccess: (created) => {
                  setSecretFor(created);
                  setMode("list");
                },
              })
            }
          />
        </FormSheet>
      )}
      {typeof mode === "object" && (
        <FormSheet title="Edit connector" onClose={() => setMode("list")}>
          <InstanceForm
            key={mode.edit.id}
            connectors={connectors.data}
            existing={mode.edit}
            pending={update.isPending}
            error={update.error}
            onCancel={() => setMode("list")}
            onSubmit={(body) =>
              update.mutate(
                {
                  id: mode.edit.id,
                  body: {
                    name: body.name,
                    config: body.config,
                    direction: body.direction,
                    conflict_policy: body.conflict_policy,
                    interval_minutes: body.interval_minutes,
                  },
                },
                { onSuccess: () => setMode("list") },
              )
            }
          />
        </FormSheet>
      )}

      {none ? (
        <p className="text-slate-600 dark:text-slate-400">
          No integrations are installed in this version.
        </p>
      ) : instances.data.length === 0 ? (
        <p className="text-slate-600 dark:text-slate-400">
          No integrations configured yet.
        </p>
      ) : (
        <ul className="space-y-3">
          {instances.data.map((i) => (
            <InstanceCard
              key={i.id}
              instance={i}
              onEdit={() => setMode({ edit: i })}
              onWebhookSecret={setSecretFor}
            />
          ))}
        </ul>
      )}
    </section>
  );
}
