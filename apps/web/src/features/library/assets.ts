import type { Schemas } from "../../lib/api/client";

export type Asset = Schemas["AssetOut"];
export type AssetDetail = Schemas["AssetDetailOut"];
export type Segment = Schemas["SegmentOut"];

export const POLL_MS = 5000;

/** Address parameters of an asset page: the start time of a video in seconds. */
export interface AssetSearch {
  t?: number;
}

/** Return true for video assets. */
export function isVideo(asset: Pick<Asset, "media_type">): boolean {
  return asset.media_type?.startsWith("video/") ?? false;
}

/** Keep only a valid start time of the address. */
export function assetSearch(search: Record<string, unknown>): AssetSearch {
  const value =
    typeof search.t === "number" || typeof search.t === "string" ? Number(search.t) : NaN;
  return Number.isFinite(value) && value >= 0 ? { t: Math.floor(value) } : {};
}

/** Return the address search of a moment of a video. */
export function momentSearch(startMs: number): AssetSearch {
  return { t: Math.floor(startMs / 1000) };
}
