import { useQuery } from "@tanstack/react-query";

import { api, type Schemas, unwrap } from "../../lib/api/client";
import { useSession } from "../../lib/session";

export type Updates = Schemas["UpdatesOut"];
export type UpdateRun = Schemas["UpdateRunOut"];
export type UpdateState = Schemas["UpdateState"];
export type UpdateStep = Schemas["UpdateStep"];

export const UPDATES_KEY = ["admin-updates"] as const;
export const ACTIVE_POLL_MS = 2_000;
const IDLE_POLL_MS = 30 * 60_000;
const STALE_MS = 60_000;

/** Load the newest version, the settings and the last updates. */
export function loadUpdates({ signal }: { signal: AbortSignal }): Promise<Updates> {
  return unwrap(api.GET("/api/v1/admin/updates", { signal }));
}

/** Follow the updates of the server; other people than instance admins get no data. */
export function useUpdates() {
  const admin = useSession().data?.is_instance_admin ?? false;
  return useQuery({
    queryKey: UPDATES_KEY,
    queryFn: loadUpdates,
    enabled: admin,
    retry: false,
    staleTime: STALE_MS,
    refetchInterval: ({ state }) => (state.data?.active ? ACTIVE_POLL_MS : IDLE_POLL_MS),
  });
}

/** Tell whether the old version came back because the new version did not start. */
export function wentBack(run: UpdateRun): boolean {
  return run.step === "start";
}

/** Tell whether an update still waits or runs. */
export function isActive(state: UpdateState): boolean {
  return state === "requested" || state === "running";
}
