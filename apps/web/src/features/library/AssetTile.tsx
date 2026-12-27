import { Link } from "@tanstack/react-router";
import { Check, Download } from "lucide-react";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";

import type { Organization } from "../../lib/session";
import { CollectionMarks } from "../collections/colors";
import type { Asset } from "./assets";
import { AssetThumbnail } from "./AssetThumbnail";
import type { FileParams } from "./listing";
import { type Selection, useSelection } from "./selection";

const ON_HOVER =
  "opacity-0 group-focus-within:opacity-100 group-hover:opacity-100 pointer-coarse:opacity-100";

/** Checkbox on a thumbnail; it stays visible while some files are selected. */
function SelectBox({
  asset,
  selection,
  tabIndex,
}: {
  asset: Asset;
  selection: Selection;
  tabIndex: number;
}) {
  const { t } = useTranslation();
  const checked = selection.has(asset.id);
  return (
    <label className={`absolute left-0.5 top-0.5 p-1.5 ${selection.count > 0 ? "" : ON_HOVER}`}>
      <input
        type="checkbox"
        className="peer sr-only"
        tabIndex={tabIndex}
        aria-label={t("selection.select", { name: asset.name })}
        checked={checked}
        onChange={(event) => {
          const { nativeEvent } = event;
          selection.toggle(asset.id, nativeEvent instanceof MouseEvent && nativeEvent.shiftKey);
        }}
      />
      <span
        aria-hidden
        className="flex size-5.5 items-center justify-center rounded-md border border-line-strong bg-raised text-on-solid outline-offset-2 outline-focus peer-checked:border-solid peer-checked:bg-solid peer-focus-visible:outline-2"
      >
        {checked && <Check className="size-3.5" />}
      </span>
    </label>
  );
}

/** One asset in the grid: thumbnail, name and collection colors; more controls on hover. */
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
  const selection = useSelection();
  const tabIndex = focusable ? 0 : -1;
  const ring = selection?.has(asset.id) ? "ring-2 ring-ink ring-offset-2 ring-offset-panel" : "";
  return (
    <div>
      <div className="group relative rounded-lg outline-offset-4 outline-focus has-[[data-grid-focus]:focus-visible]:outline-2">
        <div className={`rounded-lg ${ring}`}>
          <AssetThumbnail asset={asset} />
        </div>
        <div className="mt-2 flex items-start justify-between gap-2">
          <Link
            to="/app/$orgSlug/assets/$assetId"
            params={{ orgSlug: organization.slug, assetId: asset.id }}
            search={listing}
            tabIndex={tabIndex}
            title={asset.name}
            data-grid-focus
            onClick={(event) => {
              const byPointer = event.detail > 0 && !event.ctrlKey && !event.metaKey;
              if (!selection?.count || !byPointer) return;
              event.preventDefault();
              selection.toggle(asset.id, event.shiftKey);
            }}
            onKeyDown={(event) => {
              if (!selection || event.key !== " ") return;
              event.preventDefault();
              selection.toggle(asset.id, event.shiftKey);
            }}
            className="min-w-0 truncate text-sm text-ink outline-none after:absolute after:inset-0"
          >
            {asset.name}
          </Link>
          {aside ?? <CollectionMarks collections={asset.collections} />}
        </div>
        {selection && <SelectBox asset={asset} selection={selection} tabIndex={tabIndex} />}
        {download && asset.status !== "missing" && (
          <a
            href={`/api/v1/orgs/${organization.id}/assets/${asset.id}/download`}
            tabIndex={tabIndex}
            className={`absolute right-2 top-2 rounded-lg bg-raised p-2 text-ink shadow-pop ${ON_HOVER}`}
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
