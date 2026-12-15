import createClient from "openapi-fetch";
import type { components, paths } from "./schema";

/** Typed client generated from the backend's OpenAPI document (`make openapi`). */
export const api = createClient<paths>({
  baseUrl: window.location.origin,
  credentials: "same-origin",
  // Looked up per call (not captured at import) so tests can stub `fetch`.
  fetch: (request) => globalThis.fetch(request),
});

export type Schema = components["schemas"];

/** The backend's error envelope: `{"error": {"code", "message"}}`, or FastAPI validation detail. */
export function errorMessage(error: unknown, fallback = "Something went wrong"): string {
  if (error instanceof Error) return error.message;
  if (error && typeof error === "object") {
    const e = error as { error?: { message?: unknown }; detail?: unknown };
    if (typeof e.error?.message === "string") return e.error.message;
    if (typeof e.detail === "string") return e.detail;
    if (Array.isArray(e.detail) && e.detail.length > 0) {
      const first = e.detail[0] as { msg?: unknown };
      if (typeof first?.msg === "string") return first.msg;
    }
  }
  return fallback;
}

/** Thrown by query/mutation functions so TanStack Query surfaces a readable message. */
export class ApiError extends Error {
  readonly status: number;
  /** The parsed error envelope (`{"error": {"details": ...}}`), when the server sent one. */
  readonly body: unknown;
  constructor(status: number, message: string, body?: unknown) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.body = body;
  }
}

/** Unwrap an openapi-fetch result, throwing :class:`ApiError` on failure. */
export function unwrap<T>(result: { data?: T; error?: unknown; response: Response }): T {
  if (result.error !== undefined || result.data === undefined) {
    if (result.response.status === 204) return undefined as T;
    throw new ApiError(result.response.status, errorMessage(result.error), result.error);
  }
  return result.data;
}
