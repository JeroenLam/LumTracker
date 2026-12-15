import { useQuery } from "@tanstack/react-query";
import { api, unwrap } from "@/api/client";
import { MODULES, type ModuleDef } from "./registry";

/** A registry entry joined with what the server says about it for the signed-in user. */
export interface ModuleState extends ModuleDef {
  enabled: boolean;
}

/**
 * The modules in display order. Until `/api/modules` answers (or if it fails) every module is
 * listed as enabled, so the app never loses navigation to a slow request. Modules the server does
 * not know are dropped; media types come from the server when present.
 */
export function useModules() {
  const query = useQuery({
    queryKey: ["modules"],
    queryFn: async () => unwrap(await api.GET("/api/modules")),
  });
  const server = new Map((query.data ?? []).map((m) => [m.id, m]));
  const modules: ModuleState[] = MODULES.filter((m) => !query.data || server.has(m.id)).map(
    (m) => {
      const s = server.get(m.id);
      return {
        ...m,
        label: s?.label ?? m.label,
        mediaTypes: s?.media_types ?? m.mediaTypes,
        enabled: s?.enabled ?? true,
      };
    },
  );
  return {
    modules,
    enabledModules: modules.filter((m) => m.enabled),
    isPending: query.isPending,
    isError: query.isError,
  };
}
