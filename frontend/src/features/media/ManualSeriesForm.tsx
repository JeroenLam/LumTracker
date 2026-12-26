import { useState, type ChangeEvent, type FormEvent, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { errorMessage } from "@/api/client";
import { useModulePath } from "@/modules/useCurrentModule";
import { duplicateMediaId, useCreateManualSeries } from "./api";
import {
  EMPTY_MANUAL_SERIES,
  SERIES_STATUSES,
  validateManualSeries,
  type ManualSeriesErrors,
  type ManualSeriesField,
  type ManualSeriesFields,
  type SeriesMediaType,
} from "./manualSeries";

const input =
  "min-h-11 w-full rounded-md border border-slate-300 bg-white px-3 py-1.5 text-base dark:border-slate-700 dark:bg-slate-900";
const primary =
  "inline-flex min-h-11 items-center justify-center rounded-md bg-brand-600 px-4 text-sm font-medium text-white hover:bg-brand-700 disabled:opacity-60 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-500";
const secondary =
  "inline-flex min-h-11 items-center justify-center rounded-md border border-slate-300 px-4 text-sm font-medium hover:bg-slate-100 dark:border-slate-700 dark:hover:bg-slate-800";
const hint = "text-sm text-slate-600 dark:text-slate-400";

interface Props {
  /** The type the search was for (anime or series), chosen by default. */
  initialType?: SeriesMediaType;
  /** Prefills the title (the search text the user could not find). */
  initialTitle?: string;
  /** Called with the new series' id and any warnings (for example a cover that was not saved). */
  onCreated: (mediaId: number, warnings: string[]) => void;
  onCancel?: () => void;
}

/**
 * Add an anime or series no provider lists: title required, seasons as `number: episodes` lines.
 * The checks mirror the server's (`POST /api/media/manual/series`) and use its wording. A series
 * with the same title and type offers the existing entry instead of creating a second one.
 */
export function ManualSeriesForm({ initialType = "anime", initialTitle = "", onCreated, onCancel }: Props) {
  const [f, setF] = useState<ManualSeriesFields>({ ...EMPTY_MANUAL_SERIES, mediaType: initialType, title: initialTitle });
  const [errors, setErrors] = useState<ManualSeriesErrors>({});
  const create = useCreateManualSeries();
  const mp = useModulePath();
  const duplicate = duplicateMediaId(create.error);

  function submit(e: FormEvent) {
    e.preventDefault();
    const checked = validateManualSeries(f);
    setErrors(checked.errors ?? {});
    if (!checked.body) return;
    create.mutate(checked.body, { onSuccess: (r) => onCreated(r.id, r.warnings) });
  }

  const field = (
    key: ManualSeriesField,
    label: string,
    options: {
      help?: string;
      required?: boolean;
      textarea?: boolean;
      select?: { value: string; label: string }[];
      type?: string;
      inputMode?: "numeric" | "text" | "url";
      maxLength?: number;
    } = {},
  ): ReactNode => {
    const helpId = `ms-${key}-help`;
    const errorId = `ms-${key}-error`;
    const describedBy = [options.help ? helpId : null, errors[key] ? errorId : null].filter(Boolean).join(" ");
    const common = {
      id: `ms-${key}`,
      value: f[key],
      onChange: (e: ChangeEvent<HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement>) =>
        setF((prev) => ({ ...prev, [key]: e.target.value })),
      "aria-required": options.required ? true : undefined,
      "aria-invalid": errors[key] ? true : undefined,
      "aria-describedby": describedBy || undefined,
      className: input,
    };
    return (
      <div className="flex flex-col gap-1 text-sm">
        <label htmlFor={`ms-${key}`} className="font-medium">
          {label}
          {options.required && <span className="font-normal text-slate-500"> (required)</span>}
        </label>
        {options.select ? (
          <select {...common}>
            {options.select.map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
          </select>
        ) : options.textarea ? (
          <textarea rows={key === "seasons" ? 4 : 2} maxLength={options.maxLength} {...common} />
        ) : (
          <input
            type={options.type ?? "text"}
            inputMode={options.inputMode}
            maxLength={options.maxLength}
            {...common}
          />
        )}
        {options.help && (
          <p id={helpId} className={hint}>
            {options.help}
          </p>
        )}
        {errors[key] && (
          <p id={errorId} className="text-red-700 dark:text-red-300">
            {errors[key]}
          </p>
        )}
      </div>
    );
  };

  return (
    <form onSubmit={submit} aria-label="Add a series manually" className="space-y-4" noValidate>
      {field("mediaType", "Type", {
        select: [
          { value: "anime", label: "Anime" },
          { value: "series", label: "Series" },
        ],
      })}
      {field("title", "Title", { required: true, help: "As it is usually called.", maxLength: 512 })}
      <div className="grid gap-4 sm:grid-cols-2">
        {field("year", "Year", { help: "Optional. The year it started.", inputMode: "numeric" })}
        {field("status", "Status", { select: SERIES_STATUSES })}
      </div>
      {field("announcedTotal", "Announced total", {
        help: "Optional. The number of episodes announced in advance. Leave it empty when it is not known.",
        inputMode: "numeric",
      })}
      {field("seasons", "Seasons", {
        textarea: true,
        help: "Optional. One line per season: the number, an optional name, a colon and the episodes out, such as 1 First Season Name: 8 or 2: 10. A season without a name is shown as Season 2.",
      })}
      {field("description", "Description", { textarea: true, help: "Optional.", maxLength: 20000 })}
      {field("coverUrl", "Cover image URL", {
        type: "url",
        inputMode: "url",
        help: "Optional. A link to a picture of the cover (http or https). LumTracker keeps a copy.",
      })}

      {duplicate !== null && (
        <div role="alert" className="space-y-2 rounded-md bg-amber-50 p-3 text-sm text-amber-900 dark:bg-amber-950 dark:text-amber-200">
          <p>A series of this type with this title is already in LumTracker, so it was not added again.</p>
          <Link
            to={mp(`/media/${duplicate}`)}
            className="inline-flex min-h-11 items-center font-medium text-brand-600 underline dark:text-brand-500"
          >
            Open the existing entry
          </Link>
        </div>
      )}
      {create.isError && duplicate === null && (
        <p role="alert" className="rounded-md bg-red-50 px-3 py-2 text-sm text-red-700 dark:bg-red-950 dark:text-red-300">
          {errorMessage(create.error, "Could not add the series")}
        </p>
      )}

      <div className="flex flex-wrap gap-2">
        <button type="submit" disabled={create.isPending} className={primary}>
          {create.isPending ? "Adding..." : "Add series"}
        </button>
        {onCancel && (
          <button type="button" onClick={onCancel} className={secondary}>
            Cancel
          </button>
        )}
      </div>
    </form>
  );
}
