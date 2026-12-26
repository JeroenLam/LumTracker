import type { Schema } from "@/api/client";
import { isHttpUrl } from "./manualBook";
import { storedSeasonName } from "./units";

export type SeriesMediaType = "anime" | "series";
export type SeriesStatus = Schema["ReleaseStatus"];

/** What the add form holds: every field as text, as typed. */
export interface ManualSeriesFields {
  mediaType: SeriesMediaType;
  title: string;
  year: string;
  status: SeriesStatus;
  announcedTotal: string;
  seasons: string; // one line per season: `number [name]: episodes`
  description: string;
  coverUrl: string;
}

export type ManualSeriesField = keyof ManualSeriesFields;
export type ManualSeriesErrors = Partial<Record<ManualSeriesField, string>>;

export const EMPTY_MANUAL_SERIES: ManualSeriesFields = {
  mediaType: "anime",
  title: "",
  year: "",
  status: "releasing",
  announcedTotal: "",
  seasons: "",
  description: "",
  coverUrl: "",
};

/** The statuses a hand-made series can have (the server refuses `not_yet_released`). */
export const SERIES_STATUSES: { value: SeriesStatus; label: string }[] = [
  { value: "releasing", label: "Releasing" },
  { value: "finished", label: "Finished" },
  { value: "hiatus", label: "On hiatus" },
  { value: "cancelled", label: "Cancelled" },
];

/** The limits the server enforces (`media_api/manual_series.py`). */
export const MAX_SEASON_NUMBER = 99;
export const MAX_EPISODES = 2000;

export interface SeasonLine {
  number: number;
  episodes: number;
  /** The season's name, when the line gives one. */
  name?: string;
}

/** The longest season name the server stores (`MAX_SEASON_NAME` in `media_seasons.py`). */
export const MAX_SEASON_NAME = 256;

/**
 * One season line: the number, an optional name, a colon and the episodes out, such as
 * `1 First Season Name: 8`. `1: 8` has no name. The name is everything between the number and
 * the last colon, so it may contain colons itself.
 */
const SEASON_LINE = /^(\d+)(?:\s+(.*?))?\s*:\s*(\d+)$/;

/**
 * Parse the seasons text: one `number [name]: episodes` per line, blank lines ignored. Returns the
 * first problem as a message that names the line, or `null` when every line is valid.
 */
export function parseSeasons(text: string): { seasons: SeasonLine[]; error: string | null } {
  const seasons: SeasonLine[] = [];
  const seen = new Set<number>();
  for (const [i, raw] of text.split("\n").entries()) {
    const line = raw.trim();
    if (line === "") continue;
    const at = `Line ${i + 1}`;
    const m = SEASON_LINE.exec(line);
    if (!m) {
      return {
        seasons: [],
        error: `${at} must be a season number, an optional name, a colon and the episodes out, such as 1 First Season Name: 8 or 1: 8.`,
      };
    }
    const number = Number(m[1]);
    const name = (m[2] ?? "").trim();
    const episodes = Number(m[3]);
    if (number < 1 || number > MAX_SEASON_NUMBER) {
      return { seasons: [], error: `${at}: the season number must be from 1 to ${MAX_SEASON_NUMBER}.` };
    }
    if (episodes < 1 || episodes > MAX_EPISODES) {
      return { seasons: [], error: `${at}: the episodes out must be from 1 to ${MAX_EPISODES}.` };
    }
    if (name.length > MAX_SEASON_NAME) {
      return { seasons: [], error: `${at}: the season name can be at most ${MAX_SEASON_NAME} characters.` };
    }
    if (seen.has(number)) {
      return { seasons: [], error: `${at}: season ${number} is listed twice.` };
    }
    seen.add(number);
    seasons.push(name ? { number, episodes, name } : { number, episodes });
  }
  return { seasons, error: null };
}

const blankToNull = (s: string): string | null => (s.trim() === "" ? null : s.trim());

/** Check the add form. Returns the request body when valid, else the messages. */
export function validateManualSeries(
  f: ManualSeriesFields,
): { errors: ManualSeriesErrors; body: null } | { errors: null; body: Schema["ManualSeriesIn"] } {
  const errors: ManualSeriesErrors = {};
  const title = f.title.trim();
  if (!title) errors.title = "A series needs a title.";
  else if (title.length > 512) errors.title = "A title can be at most 512 characters.";

  let year: number | null = null;
  if (f.year.trim() !== "") {
    const n = Number(f.year.trim());
    if (!/^\d+$/.test(f.year.trim()) || n < 1 || n > 9999) errors.year = "Year must be a whole number between 1 and 9999.";
    else year = n;
  }

  let announcedTotal: number | null = null;
  if (f.announcedTotal.trim() !== "") {
    const n = Number(f.announcedTotal.trim());
    if (!/^\d+$/.test(f.announcedTotal.trim()) || n < 1) {
      errors.announcedTotal = "The announced total must be a whole number of 1 or more.";
    } else announcedTotal = n;
  }

  const parsed = parseSeasons(f.seasons);
  if (parsed.error) errors.seasons = parsed.error;

  const description = blankToNull(f.description);
  if (description && description.length > 20000) errors.description = "A description can be at most 20000 characters.";
  const coverUrl = blankToNull(f.coverUrl);
  if (coverUrl && !isHttpUrl(coverUrl)) errors.coverUrl = "The cover must be an http or https image URL.";

  if (Object.keys(errors).length > 0) return { errors, body: null };
  return {
    errors: null,
    body: {
      media_type: f.mediaType,
      title,
      year,
      description,
      cover_url: coverUrl,
      release_status: f.status,
      announced_total: announcedTotal,
      seasons: parsed.seasons,
    },
  };
}

/** A media unit as the episodes panel reads it (only `kind`, `season_number` and `number` matter). */
export interface UnitLike {
  kind: string;
  season_number: number;
  number: number;
}

/** Episodes out per season: the highest episode number stored (episodes are numbered 1..n). */
export function episodesOut(units: readonly UnitLike[]): Map<number, number> {
  const out = new Map<number, number>();
  for (const u of units) {
    if (u.kind !== "episode") continue;
    out.set(u.season_number, Math.max(out.get(u.season_number) ?? 0, u.number));
  }
  return out;
}

/** What the episodes panel holds: the announced total, the status, each season's count and a new season. */
export interface EpisodeFields {
  announcedTotal: string;
  status: string;
  seasons: Record<number, string>;
  /** Each season's name as typed; blank means no name. */
  names: Record<number, string>;
  newSeasonNumber: string;
  newSeasonEpisodes: string;
  newSeasonName: string;
}

export type EpisodeErrors = Partial<
  Record<"announcedTotal" | "newSeasonNumber" | "newSeasonEpisodes" | "newSeasonName", string> &
    Record<`season-${number}` | `name-${number}`, string>
>;

/** The form as the media has it now. */
export function episodeFields(
  media: { unit_count: number | null; release_status: string; season_names?: Record<string, string> },
  out: Map<number, number>,
): EpisodeFields {
  const seasons: Record<number, string> = {};
  const names: Record<number, string> = {};
  for (const [n, count] of out) {
    seasons[n] = String(count);
    names[n] = storedSeasonName(media.season_names, n) ?? "";
  }
  return {
    announcedTotal: media.unit_count === null ? "" : String(media.unit_count),
    status: media.release_status,
    seasons,
    names,
    newSeasonNumber: "",
    newSeasonEpisodes: "",
    newSeasonName: "",
  };
}

const whole = (s: string): number | null => (/^\d+$/.test(s) ? Number(s) : null);

/**
 * The PATCH body for the episodes panel. Only what changed is sent: an unchanged field is left out,
 * and `seasons` lists only the seasons whose count or name differs. A season whose name changed but
 * whose count did not is sent with its current count, so no episode is added. A blank name clears
 * the season's name (`null`). A count that would go down is not refused here: the server answers
 * 422 and its message is shown. `body` is `null` when there are errors or nothing changed.
 */
export function episodePatch(
  media: { unit_count: number | null; release_status: string; season_names?: Record<string, string> },
  out: Map<number, number>,
  f: EpisodeFields,
): { errors: EpisodeErrors; body: Schema["ManualSeriesPatch"] | null } {
  const errors: EpisodeErrors = {};
  const body: Schema["ManualSeriesPatch"] = {};

  const total = f.announcedTotal.trim();
  const currentTotal = media.unit_count === null ? "" : String(media.unit_count);
  if (total !== currentTotal) {
    if (total === "") body.announced_total = null;
    else if (whole(total) === null || whole(total) === 0) errors.announcedTotal = "The announced total must be a whole number of 1 or more.";
    else body.announced_total = whole(total);
  }

  if (f.status !== media.release_status) body.release_status = f.status as SeriesStatus;

  const seasons: Schema["SeasonIn"][] = [];
  for (const [key, count] of out) {
    const n = whole((f.seasons[key] ?? "").trim());
    const name = (f.names[key] ?? "").trim();
    if (n === null || n < 1 || n > MAX_EPISODES) {
      errors[`season-${key}`] = `Season ${key}: enter the episodes out, from 1 to ${MAX_EPISODES}.`;
      continue;
    }
    if (name.length > MAX_SEASON_NAME) {
      errors[`name-${key}`] = `Season ${key}: the name can be at most ${MAX_SEASON_NAME} characters.`;
      continue;
    }
    const nameChanged = name !== (storedSeasonName(media.season_names, key) ?? "");
    if (n !== count || nameChanged) {
      seasons.push(nameChanged ? { number: key, episodes: n, name: name || null } : { number: key, episodes: n });
    }
  }

  const newNumber = f.newSeasonNumber.trim();
  const newEpisodes = f.newSeasonEpisodes.trim();
  const newName = f.newSeasonName.trim();
  if (newNumber !== "" || newEpisodes !== "" || newName !== "") {
    const number = whole(newNumber);
    const episodes = whole(newEpisodes);
    if (number === null || number < 1 || number > MAX_SEASON_NUMBER) {
      errors.newSeasonNumber = `The season number must be from 1 to ${MAX_SEASON_NUMBER}.`;
    } else if (out.has(number)) {
      errors.newSeasonNumber = `Season ${number} is already listed above: change its count or name instead.`;
    }
    if (episodes === null || episodes < 1 || episodes > MAX_EPISODES) {
      errors.newSeasonEpisodes = `Episodes out must be from 1 to ${MAX_EPISODES}.`;
    }
    if (newName.length > MAX_SEASON_NAME) {
      errors.newSeasonName = `The name can be at most ${MAX_SEASON_NAME} characters.`;
    }
    if (!errors.newSeasonNumber && !errors.newSeasonEpisodes && !errors.newSeasonName && number !== null && episodes !== null) {
      seasons.push(newName ? { number, episodes, name: newName } : { number, episodes });
    }
  }

  if (seasons.length > 0) body.seasons = seasons;

  if (Object.keys(errors).length > 0 || Object.keys(body).length === 0) return { errors, body: null };
  return { errors, body };
}
