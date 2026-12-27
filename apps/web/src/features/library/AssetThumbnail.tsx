import { Film, ImageIcon, Play } from "lucide-react";
import { useTranslation } from "react-i18next";

import { formatDuration } from "../../lib/format";
import { type Asset, isVideo } from "./assets";
import { AssetState } from "./AssetState";

/** Icon or state that stands in for an asset without a thumbnail. */
function Placeholder({ asset }: { asset: Asset }) {
  if (asset.status !== "ready") return <AssetState asset={asset} />;
  const Icon = isVideo(asset) ? Film : ImageIcon;
  return <Icon aria-hidden className="size-7 text-muted" />;
}

/** Thumbnail of an asset, or its state while there is none; videos show their length. */
export function AssetThumbnail({ asset }: { asset: Asset }) {
  const { t } = useTranslation();
  return (
    <div className="relative flex aspect-[4/3] items-center justify-center overflow-hidden rounded-lg bg-hover">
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
      {asset.thumbnail_url && asset.status !== "ready" && (
        <span className="absolute bottom-2 left-2">
          <AssetState asset={asset} />
        </span>
      )}
      {isVideo(asset) && asset.duration_ms !== null && (
        <span className="absolute bottom-2 right-2 inline-flex items-center gap-1 rounded-md bg-black/75 px-1.5 py-0.5 text-[0.75rem] font-medium text-white tabular-nums">
          <Play aria-hidden className="size-2.5 fill-current" />
          <span className="sr-only">{t("asset.duration")} </span>
          {formatDuration(asset.duration_ms)}
        </span>
      )}
    </div>
  );
}
