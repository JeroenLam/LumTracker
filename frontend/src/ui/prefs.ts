/** Name of the cookie that mirrors the saved layout mode, so the first paint is right. */
export const UI_COOKIE = "lumtracker_ui";
const MAX_AGE_SECONDS = 365 * 24 * 60 * 60;

/** What the user chose: pick by device, or force one layout. */
export type UiModeSetting = "auto" | "mobile" | "desktop";
export const UI_MODE_SETTINGS: readonly UiModeSetting[] = ["auto", "mobile", "desktop"];
export const DEFAULT_UI_MODE: UiModeSetting = "auto";

/** The layout that is rendered. */
export type UiMode = "mobile" | "desktop";

export function parseUiModeSetting(value: unknown): UiModeSetting {
  return UI_MODE_SETTINGS.find((m) => m === value) ?? DEFAULT_UI_MODE;
}

function cookieValue(): string | null {
  for (const part of document.cookie.split(";")) {
    const [name, ...rest] = part.trim().split("=");
    if (name === UI_COOKIE) return rest.join("=");
  }
  return null;
}

/** The saved setting; a missing or corrupt cookie reads as `auto`. */
export function readUiModeSetting(): UiModeSetting {
  try {
    const raw = cookieValue();
    if (!raw) return DEFAULT_UI_MODE;
    const data = JSON.parse(decodeURIComponent(raw)) as { mode?: unknown } | null;
    return parseUiModeSetting(data?.mode);
  } catch {
    return DEFAULT_UI_MODE;
  }
}

/** Save the setting. The cookie lasts a year and is never sent cross-site. */
export function writeUiModeSetting(mode: UiModeSetting): void {
  try {
    const secure = window.location.protocol === "https:" ? "; Secure" : "";
    document.cookie = `${UI_COOKIE}=${encodeURIComponent(JSON.stringify({ mode }))}; Path=/; Max-Age=${MAX_AGE_SECONDS}; SameSite=Lax${secure}`;
  } catch {
    /* cookies unavailable: the choice holds for this visit only */
  }
}

/** Forget the saved setting. */
export function clearUiModeSetting(): void {
  document.cookie = `${UI_COOKIE}=; Path=/; Max-Age=0; SameSite=Lax`;
}
