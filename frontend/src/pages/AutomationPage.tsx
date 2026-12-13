import { FormSheet } from "@/components/FormSheet";
import { useState } from "react";
import { ErrorMessage } from "@/components/ErrorMessage";
import { Spinner } from "@/components/Spinner";
import { useRules } from "@/features/automation/api";
import { RuleCard } from "@/features/automation/RuleCard";
import { RuleForm } from "@/features/automation/RuleForm";

/** Automation: what happens when a new episode of something you track appears. */
export function AutomationPage() {
  const rules = useRules();
  const [adding, setAdding] = useState(false);

  if (rules.isPending) return <Spinner label="Loading rules…" />;
  if (rules.isError) return <ErrorMessage error={rules.error} />;

  return (
    <section className="space-y-4">
      <div className="flex items-center gap-3">
        <h2 className="text-xl font-semibold">Automation</h2>
        {!adding && (
          <button
            type="button"
            onClick={() => setAdding(true)}
            className="ml-auto rounded-md bg-brand-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-brand-700"
          >
            Add rule
          </button>
        )}
      </div>
      <p className="text-sm text-slate-600 dark:text-slate-400">
        Rules run once for each new episode or chapter of an item in your
        library. They are off until you enable them.
      </p>
      {adding && (
        <FormSheet title="Add rule" onClose={() => setAdding(false)}>
          <RuleForm onDone={() => setAdding(false)} />
        </FormSheet>
      )}
      {rules.data.length === 0 ? (
        <p className="text-slate-600 dark:text-slate-400">No rules yet.</p>
      ) : (
        <ul className="space-y-3">
          {rules.data.map((r) => (
            <RuleCard key={r.id} rule={r} />
          ))}
        </ul>
      )}
    </section>
  );
}
