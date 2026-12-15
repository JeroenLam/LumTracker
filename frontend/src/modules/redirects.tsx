import { Navigate, useLocation, useParams } from "react-router-dom";
import { Spinner } from "@/components/Spinner";
import { useMedia } from "@/features/media/api";
import { moduleOfMediaType } from "./registry";
import { useStartPage } from "./startPage";
import { useDefaultModule } from "./useCurrentModule";
import { useModules } from "./useModules";

/**
 * `/` and the pre-module URLs (`/library`, `/groups/3`, ...): the same path inside the default
 * module, keeping the query string and hash. `/` itself opens the module's home, or the hub when
 * the user chose it as the start page and has more than one module. `/home` is an alias of the
 * default module's home.
 */
export function LegacyRedirect() {
  const { pathname, search, hash } = useLocation();
  const module = useDefaultModule();
  const { enabledModules } = useModules();
  const start = useStartPage();
  if (pathname === "/" && start === "hub" && enabledModules.length > 1) {
    return <Navigate to={`/hub${search}${hash}`} replace />;
  }
  const path = pathname === "/" ? "/home" : pathname;
  return <Navigate to={`${module.basePath}${path}${search}${hash}`} replace />;
}

/** `/media/:id`: the media page inside the module that owns the media's type. */
export function MediaRedirect() {
  const raw = useParams().id ?? "";
  const id = Number(raw);
  const { search, hash } = useLocation();
  const fallback = useDefaultModule();
  const media = useMedia(id);
  if (media.isPending && Number.isInteger(id) && id > 0) return <Spinner label="Opening" />;
  // An unknown media (or one of a type no module owns) still gets the normal not-found page.
  const owner = media.data ? moduleOfMediaType(media.data.media_type) : undefined;
  const base = (owner ?? fallback).basePath;
  return <Navigate to={`${base}/media/${raw}${search}${hash}`} replace />;
}
