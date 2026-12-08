import { CircleAlert, FileQuestion, Film, ImageIcon, LoaderCircle } from "lucide-react";

import { type Asset, isVideo } from "./assets";

/** Icon that stands in for an asset without a thumbnail. */
function Placeholder({ asset }: { asset: Asset }) {
  const icon = "size-8 text-neutral-400";
  if (asset.status === "pending") {
    return <LoaderCircle aria-hidden className={`${icon} motion-safe:animate-spin`} />;
  }
  if (asset.status === "failed") return <CircleAlert aria-hidden className={icon} />;
  if (asset.status === "missing") return <FileQuestion aria-hidden className={icon} />;
  if (isVideo(asset)) return <Film aria-hidden className={icon} />;
  return <ImageIcon aria-hidden className={icon} />;
}

/** Square thumbnail of an asset, or an icon for its state. */
export function AssetThumbnail({ asset }: { asset: Asset }) {
  return (
    <div className="flex aspect-square items-center justify-center overflow-hidden rounded-md bg-neutral-100 dark:bg-neutral-800">
      {asset.thumbnail_url ? (
        <img
          src={asset.thumbnail_url}
          alt=""
          loading="lazy"
          decoding="async"
          className="size-full object-cover"
        />
      ) : (
        <Placeholder asset={asset} />
      )}
    </div>
  );
}
