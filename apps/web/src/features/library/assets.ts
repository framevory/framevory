import type { Schemas } from "../../lib/api/client";

export type Asset = Schemas["AssetOut"];
export type AssetDetail = Schemas["AssetDetailOut"];

export const POLL_MS = 5000;

/** Return true when Framevory does not index the asset type. */
export function isVideo(asset: Pick<Asset, "media_type">): boolean {
  return asset.media_type?.startsWith("video/") ?? false;
}
