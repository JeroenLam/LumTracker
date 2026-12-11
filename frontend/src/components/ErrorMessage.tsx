import { errorMessage } from "@/api/client";

export function ErrorMessage({ error, className = "" }: { error: unknown; className?: string }) {
  return (
    <p
      role="alert"
      className={`rounded-md bg-red-50 px-3 py-2 text-sm text-red-700 dark:bg-red-950 dark:text-red-300 ${className}`}
    >
      {errorMessage(error)}
    </p>
  );
}
