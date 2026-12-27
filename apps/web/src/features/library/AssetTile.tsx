import { Link } from "@tanstack/react-router";
import { Download } from "lucide-react";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";

import type { Organization } from "../../lib/session";
import { CollectionMarks } from "../collections/colors";
import type { Asset } from "./assets";
import { AssetThumbnail } from "./AssetThumbnail";
import type { FileParams } from "./listing";

/** One asset in the grid: thumbnail, name, collection colors and a download link on hover. */
export function AssetTile({
  asset,
  organization,
  listing = {},
  focusable = true,
  download = true,
  aside,
  children,
}: {
  asset: Asset;
  organization: Organization;
  listing?: FileParams;
  focusable?: boolean;
  download?: boolean;
  aside?: ReactNode;
  children?: ReactNode;
}) {
  const { t } = useTranslation();
  const tabIndex = focusable ? 0 : -1;
  return (
    <div>
      <div className="group relative rounded-lg outline-offset-4 outline-focus has-[[data-grid-focus]:focus-visible]:outline-2">
        <AssetThumbnail asset={asset} />
        <div className="mt-2 flex items-start justify-between gap-2">
          <Link
            to="/app/$orgSlug/assets/$assetId"
            params={{ orgSlug: organization.slug, assetId: asset.id }}
            search={listing}
            tabIndex={tabIndex}
            title={asset.name}
            data-grid-focus
            className="min-w-0 truncate text-sm text-ink outline-none after:absolute after:inset-0"
          >
            {asset.name}
          </Link>
          {aside ?? <CollectionMarks collections={asset.collections} />}
        </div>
        {download && asset.status !== "missing" && (
          <a
            href={`/api/v1/orgs/${organization.id}/assets/${asset.id}/download`}
            tabIndex={tabIndex}
            className="absolute right-2 top-2 rounded-lg bg-raised p-2 text-ink opacity-0 shadow-pop focus-visible:opacity-100 group-focus-within:opacity-100 group-hover:opacity-100 pointer-coarse:opacity-100"
            aria-label={t("library.downloadName", { name: asset.name })}
          >
            <Download aria-hidden className="size-4" />
          </a>
        )}
      </div>
      {children}
    </div>
  );
}
