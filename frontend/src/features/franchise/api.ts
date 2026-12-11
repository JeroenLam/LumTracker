import { useQuery } from "@tanstack/react-query";
import { api, unwrap, type Schema } from "@/api/client";

export type Franchise = Schema["FranchiseOut"];
export type FranchisePart = Schema["FranchisePartOut"];

/** The franchise a work belongs to, with the user's progress per part. */
export function useFranchise(mediaId: number) {
  return useQuery({
    queryKey: ["franchise", mediaId],
    queryFn: async () =>
      unwrap(await api.GET("/api/media/{media_id}/franchise", { params: { path: { media_id: mediaId } } })),
    enabled: Number.isInteger(mediaId) && mediaId > 0,
  });
}
