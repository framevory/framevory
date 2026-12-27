import { type QueryKey, useInfiniteQuery } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";

import { Alert, Spinner } from "../../components/ui";
import type { Schemas } from "../../lib/api/client";
import { errorMessage } from "../../lib/errors";
import { useCanDownload } from "../../lib/policies";
import type { Organization } from "../../lib/session";
import { POLL_MS } from "./assets";
import { AssetGrid } from "./AssetGrid";
import { AssetTile } from "./AssetTile";
import type { FileParams } from "./listing";
import { SelectableFiles } from "./SelectableFiles";
import type { Removal } from "./SelectionBar";

export const PAGE_SIZE = 60;

type AssetPage = Schemas["AssetPage"];

interface AssetFeedProps {
  organization: Organization;
  queryKey: QueryKey;
  load: (cursor: string | undefined, signal: AbortSignal) => Promise<AssetPage>;
  listing: FileParams;
  label: string;
  empty: ReactNode;
  removal?: Removal;
}

/** Pages of selectable assets in a virtualized grid, refreshed while some are processed. */
export function AssetFeed({
  organization,
  queryKey,
  load,
  listing,
  label,
  empty,
  removal,
}: AssetFeedProps) {
  const { t } = useTranslation();
  const canDownload = useCanDownload(organization);
  const assets = useInfiniteQuery({
    queryKey,
    initialPageParam: undefined as string | undefined,
    queryFn: ({ pageParam, signal }) => load(pageParam, signal),
    getNextPageParam: (page) => page.next_cursor ?? undefined,
    refetchInterval: (query) =>
      query.state.data?.pages.some((page) => page.items.some((item) => item.status === "pending"))
        ? POLL_MS
        : false,
  });
  if (assets.isPending) return <Spinner label={t("common.loading")} />;
  if (assets.isError) return <Alert>{errorMessage(assets.error, t)}</Alert>;
  const items = assets.data.pages.flatMap((page) => page.items);
  return (
    <SelectableFiles organization={organization} assets={items} removal={removal}>
      {items.length === 0 ? (
        empty
      ) : (
        <AssetGrid
          items={items}
          label={label}
          hasMore={assets.hasNextPage}
          loadingMore={assets.isFetchingNextPage}
          onLoadMore={() => void assets.fetchNextPage({ cancelRefetch: false })}
          renderItem={(asset, focusable) => (
            <AssetTile
              asset={asset}
              organization={organization}
              listing={listing}
              focusable={focusable}
              download={canDownload}
            />
          )}
        />
      )}
    </SelectableFiles>
  );
}
