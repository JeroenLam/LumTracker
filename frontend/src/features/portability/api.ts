import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, errorMessage, type Schema } from "@/api/client";
import type { ConflictPolicy, SourceOption } from "./sources";

export type ImportReport = Schema["ImportReport"];
export type CommitReport = Schema["CommitReport"];
export type Job = Schema["ImportJobOut"];
export type Counters = Schema["Counters"];
export type BggRequest = Schema["BggImportRequest"];
export type BggPreview = Schema["BggPreview"];
export type BggStatus = Schema["BggStatus"];

/** The user's choice of what to import; either a file or an AniList username. */
export type ImportInput =
  | { kind: "file"; source: SourceOption["source"]; file: File }
  | { kind: "username"; source: "anilist"; username: string };

export interface CommitOptions {
  on_conflict: ConflictPolicy;
  skip_unmatched: boolean;
}

/**
 * The import endpoints accept multipart uploads next to JSON, which the typed client does not
 * model, so these calls use `fetch` directly (response types still come from the schema).
 */
async function send<T>(path: string, init: RequestInit): Promise<T> {
  const response = await globalThis.fetch(new Request(new URL(path, window.location.origin), init));
  const text = await response.text();
  const body: unknown = text ? JSON.parse(text) : undefined;
  if (!response.ok) throw new ApiError(response.status, errorMessage(body));
  return body as T;
}

function request(input: ImportInput, options: Partial<CommitOptions>): RequestInit {
  if (input.kind === "username") {
    return {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ source: input.source, username: input.username, ...options }),
    };
  }
  const form = new FormData();
  form.append("source", input.source);
  form.append("file", input.file);
  if (options.on_conflict) form.append("on_conflict", options.on_conflict);
  if (options.skip_unmatched !== undefined) form.append("skip_unmatched", String(options.skip_unmatched));
  return { method: "POST", credentials: "same-origin", body: form };
}

export function usePreview() {
  return useMutation({
    mutationFn: (input: ImportInput) => send<ImportReport>("/api/import/preview", request(input, {})),
  });
}

export function useCommit() {
  return useMutation({
    mutationFn: ({ input, options }: { input: ImportInput; options: CommitOptions }) =>
      send<Job>("/api/import/commit", request(input, options)),
  });
}

const json = (body: unknown): RequestInit => ({
  method: "POST",
  credentials: "same-origin",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

/** Whether the server has a BoardGameGeek token (the BGG import needs one). */
export function useBggStatus() {
  return useQuery({
    queryKey: ["import-bgg-status"],
    queryFn: () => send<BggStatus>("/api/import/bgg/status", { credentials: "same-origin" }),
  });
}

export function useBggPreview() {
  return useMutation({
    mutationFn: (request: BggRequest) => send<BggPreview>("/api/import/bgg/preview", json(request)),
  });
}

export function useBggCommit() {
  return useMutation({
    mutationFn: (request: BggRequest) => send<Job>("/api/import/bgg/commit", json(request)),
  });
}

export const isActive = (job: Pick<Job, "state"> | undefined) =>
  job !== undefined && (job.state === "pending" || job.state === "running");

/** Poll a job until it finishes; refreshes the library once it is done. */
export function useJob(jobId: string | null, pollMs = 1000) {
  const qc = useQueryClient();
  return useQuery({
    queryKey: ["import-job", jobId],
    enabled: jobId !== null,
    queryFn: async () => {
      const job = await send<Job>(`/api/import/jobs/${jobId}`, { credentials: "same-origin" });
      if (!isActive(job)) {
        void qc.invalidateQueries({ queryKey: ["library"] });
        void qc.invalidateQueries({ queryKey: ["games"] });
      }
      return job;
    },
    refetchInterval: (query) => (query.state.error || !isActive(query.state.data) ? false : pollMs),
  });
}

/** Fetch the backup and hand it to the browser as a file download. */
export async function downloadBackup(): Promise<string> {
  const response = await globalThis.fetch(
    new Request(new URL("/api/export", window.location.origin), { credentials: "same-origin" }),
  );
  if (!response.ok) throw new ApiError(response.status, errorMessage(await response.json().catch(() => undefined)));
  const disposition = response.headers.get("Content-Disposition") ?? "";
  const filename = /filename="([^"]+)"/.exec(disposition)?.[1] ?? "lumtracker-backup.json";
  const url = URL.createObjectURL(await response.blob());
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
  return filename;
}

export function useExport() {
  return useMutation({ mutationFn: downloadBackup });
}
