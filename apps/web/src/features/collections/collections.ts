import { useQuery } from "@tanstack/react-query";

import { api, type Schemas, unwrap } from "../../lib/api/client";

export type Collection = Schemas["CollectionOut"];

/** Load the collections that the member may see. */
export function useCollections(orgId: string) {
  return useQuery({
    queryKey: ["collections", orgId],
    queryFn: ({ signal }) =>
      unwrap(
        api.GET("/api/v1/orgs/{org_id}/collections", {
          params: { path: { org_id: orgId } },
          signal,
        }),
      ),
  });
}
