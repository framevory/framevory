import { queryOptions } from "@tanstack/react-query";

import { api, type Schemas, unwrap } from "../../lib/api/client";

export type Asset = Schemas["AssetOut"];
export type AssetDetail = Schemas["AssetDetailOut"];
export type Segment = Schemas["SegmentOut"];

export const POLL_MS = 5000;

/** Return true for video assets. */
export function isVideo(asset: Pick<Asset, "media_type">): boolean {
  return asset.media_type?.startsWith("video/") ?? false;
}

/** Options that load one asset with its details. */
export function assetOptions(orgId: string, assetId: string) {
  return queryOptions({
    queryKey: ["asset", orgId, assetId],
    queryFn: ({ signal }) =>
      unwrap(
        api.GET("/api/v1/orgs/{org_id}/assets/{asset_id}", {
          params: { path: { org_id: orgId, asset_id: assetId } },
          signal,
        }),
      ),
  });
}
