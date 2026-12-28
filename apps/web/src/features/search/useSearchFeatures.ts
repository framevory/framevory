import { useQuery } from "@tanstack/react-query";

import { api, unwrap } from "../../lib/api/client";

/** Read which AI models help the search of an organization. */
export function useSearchFeatures(orgId: string | undefined) {
  return useQuery({
    queryKey: ["search-features", orgId],
    enabled: orgId !== undefined,
    queryFn: ({ signal }) =>
      unwrap(
        api.GET("/api/v1/orgs/{org_id}/search/features", {
          params: { path: { org_id: orgId ?? "" } },
          signal,
        }),
      ),
  });
}
