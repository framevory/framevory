import { CircleAlert, FileQuestion, Film, ImageIcon, LoaderCircle } from "lucide-react";
import { useTranslation } from "react-i18next";

import { formatDuration } from "../../lib/format";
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

/** Square thumbnail of an asset, or an icon for its state; videos show their length. */
export function AssetThumbnail({ asset }: { asset: Asset }) {
  const { t } = useTranslation();
  return (
    <div className="relative flex aspect-square items-center justify-center overflow-hidden rounded-md bg-neutral-100 dark:bg-neutral-800">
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
      {isVideo(asset) && asset.duration_ms !== null && (
        <span className="absolute bottom-1 right-1 inline-flex items-center gap-1 rounded bg-black/75 px-1.5 py-0.5 text-xs font-medium text-white tabular-nums">
          <Film aria-hidden className="size-3" />
          <span className="sr-only">{t("asset.duration")} </span>
          {formatDuration(asset.duration_ms)}
        </span>
      )}
    </div>
  );
}
