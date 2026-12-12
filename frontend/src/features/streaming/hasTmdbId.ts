/** Whether the work has a TMDB id (the source of the data); movies and series only. */
export function hasTmdbId(media: {
  media_type: string;
  external_ids: { provider: string }[];
}) {
  return (
    (media.media_type === "movie" || media.media_type === "series") &&
    media.external_ids.some((x) => x.provider === "tmdb")
  );
}
