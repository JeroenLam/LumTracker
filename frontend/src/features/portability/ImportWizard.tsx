import { useState } from "react";
import { ErrorMessage } from "@/components/ErrorMessage";
import { useCommit, usePreview, type CommitOptions, type ImportInput, type ImportReport } from "./api";
import { OptionsStep } from "./OptionsStep";
import { PreviewStep } from "./PreviewStep";
import { ProgressStep } from "./ProgressStep";
import { SourceStep } from "./SourceStep";

type Step =
  | { name: "source" }
  | { name: "preview"; input: ImportInput; report: ImportReport }
  | { name: "options"; input: ImportInput; report: ImportReport }
  | { name: "progress"; jobId: string };

const TITLES = { source: "1. Choose a source", preview: "2. Review", options: "3. Options", progress: "4. Import" };

/** Import wizard: source, dry-run preview, options, then a live progress view. */
export function ImportWizard({ pollMs }: { pollMs?: number }) {
  const [step, setStep] = useState<Step>({ name: "source" });
  const preview = usePreview();
  const commit = useCommit();

  function reset() {
    preview.reset();
    commit.reset();
    setStep({ name: "source" });
  }

  function runPreview(input: ImportInput) {
    preview.mutate(input, { onSuccess: (report) => setStep({ name: "preview", input, report }) });
  }

  function start(input: ImportInput, options: CommitOptions) {
    commit.mutate({ input, options }, { onSuccess: (job) => setStep({ name: "progress", jobId: job.id }) });
  }

  return (
    <section aria-labelledby="import-heading" className="rounded-lg border border-slate-200 p-4 dark:border-slate-800">
      <h2 id="import-heading" className="text-lg font-semibold">
        Import
      </h2>
      <p className="mb-3 text-sm text-slate-500">{TITLES[step.name]}</p>
      {step.name === "source" && (
        <>
          <SourceStep
            busy={preview.isPending}
            onPreview={runPreview}
            onBggStarted={(jobId) => setStep({ name: "progress", jobId })}
          />
          {preview.isError && <ErrorMessage error={preview.error} className="mt-3" />}
        </>
      )}
      {step.name === "preview" && (
        <PreviewStep report={step.report} onBack={reset} onContinue={() => setStep({ ...step, name: "options" })} />
      )}
      {step.name === "options" && (
        <>
          <OptionsStep
            report={step.report}
            busy={commit.isPending}
            onBack={() => setStep({ ...step, name: "preview" })}
            onStart={(options) => start(step.input, options)}
          />
          {commit.isError && <ErrorMessage error={commit.error} className="mt-3" />}
        </>
      )}
      {step.name === "progress" && <ProgressStep jobId={step.jobId} pollMs={pollMs} onReset={reset} />}
    </section>
  );
}
