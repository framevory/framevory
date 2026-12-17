import { Link } from "@tanstack/react-router";
import { Download } from "lucide-react";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";

import { formatBytes } from "../../lib/format";
import type { Organization } from "../../lib/session";
import type { Asset } from "./assets";
import { AssetThumbnail } from "./AssetThumbnail";

/** One asset in the grid: thumbnail, name, state and download link. */
export function AssetTile({
  asset,
  organization,
  focusable = true,
  download = true,
  children,
}: {
  asset: Asset;
  organization: Organization;
  focusable?: boolean;
  download?: boolean;
  children?: ReactNode;
}) {
  const { t, i18n } = useTranslation();
  const tabIndex = focusable ? 0 : -1;
  return (
    <div className="h-full rounded-lg bg-white p-2 shadow-sm ring-1 ring-neutral-200 dark:bg-neutral-900 dark:ring-neutral-800">
      <Link
        to="/app/$orgSlug/assets/$assetId"
        params={{ orgSlug: organization.slug, assetId: asset.id }}
        tabIndex={tabIndex}
        data-grid-focus
        className="block rounded-md focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-indigo-600"
      >
        <AssetThumbnail asset={asset} />
        <span className="mt-2 block truncate px-1 text-sm font-medium">{asset.name}</span>
      </Link>
      {children}
      <div className="mt-1 flex items-center justify-between gap-2 px-1 text-xs text-neutral-500">
        <span className="truncate">
          {asset.status === "ready"
            ? formatBytes(asset.size, i18n.language)
            : t(`library.statuses.${asset.status}`)}
        </span>
        {download && asset.status !== "missing" && (
          <a
            href={`/api/v1/orgs/${organization.id}/assets/${asset.id}/download`}
            tabIndex={tabIndex}
            className="shrink-0 rounded p-1 text-indigo-600 hover:bg-neutral-100 dark:text-indigo-400 dark:hover:bg-neutral-800"
            aria-label={t("library.downloadName", { name: asset.name })}
          >
            <Download aria-hidden className="size-4" />
          </a>
        )}
      </div>
    </div>
  );
}
