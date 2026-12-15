import { Navigate, useLocation, useParams } from "react-router-dom";
import { Spinner } from "@/components/Spinner";
import { useMedia } from "@/features/media/api";
import { moduleOfMediaType } from "./registry";
import { useDefaultModule } from "./useCurrentModule";

/**
 * `/` and the pre-module URLs (`/library`, `/groups/3`, ...): the same path inside the default
 * module, keeping the query string and hash. `/` itself opens the module's home.
 */
export function LegacyRedirect() {
  const { pathname, search, hash } = useLocation();
  const module = useDefaultModule();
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
