import { useQuery } from "@tanstack/react-query";

import { api, type Schemas, unwrap } from "./api/client";

export type Policies = Schemas["PoliciesBody"];

/** Return the query key of an organization's policies. */
export function policiesKey(orgId: string) {
  return ["policies", orgId] as const;
}

/** Load the policies of an organization; every member may read them. */
export function usePolicies(orgId: string | undefined) {
  return useQuery({
    queryKey: policiesKey(orgId ?? ""),
    queryFn: ({ signal }) =>
      unwrap(
        api.GET("/api/v1/orgs/{org_id}/policies", {
          params: { path: { org_id: orgId ?? "" } },
          signal,
        }),
      ),
    enabled: Boolean(orgId),
    staleTime: 60_000,
  });
}

/** Return true when the member may download originals; viewers follow the policy. */
export function useCanDownload(organization: { id: string; role: string }): boolean {
  const policies = usePolicies(organization.id);
  return organization.role !== "viewer" || (policies.data?.viewer_downloads ?? false);
}
