import { noop, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";
import { ChevronLeft, ChevronRight } from "lucide-react";
import { type ReactNode, useEffect } from "react";
import { useTranslation } from "react-i18next";

import { api, unwrap } from "../../lib/api/client";
import type { Organization } from "../../lib/session";
import { recallOrder } from "../search/resultOrder";
import { assetOptions } from "./assets";
import { type FileParams, listQuery } from "./listing";

const FRESH_MS = 30_000;
const KEEPS_ARROWS = "input, textarea, select, video, audio, [role=dialog], [role=menu]";
const ARROW =
  "absolute top-1/2 z-10 flex size-9 -translate-y-1/2 items-center justify-center rounded-lg border border-line bg-raised text-body shadow-pop hover:bg-hover hover:text-ink lg:shadow-none";

interface Neighbors {
  previous?: string | null;
  next?: string | null;
}

/** Return the files before and after a file in the list that it was opened from. */
function useNeighbors(organization: Organization, assetId: string, params: FileParams): Neighbors {
  const query = listQuery(params);
  const listed = useQuery({
    queryKey: ["assets", organization.id, "neighbors", assetId, query],
    enabled: query !== undefined,
    staleTime: FRESH_MS,
    queryFn: ({ signal }) =>
      unwrap(
        api.GET("/api/v1/orgs/{org_id}/assets/{asset_id}/neighbors", {
          params: { path: { org_id: organization.id, asset_id: assetId }, query },
          signal,
        }),
      ),
  });
  if (query) return listed.data ?? {};
  const ids = recallOrder(organization.id, params);
  const index = ids.indexOf(assetId);
  return index < 0 ? {} : { previous: ids[index - 1], next: ids[index + 1] };
}

/** Links to the previous and the next file beside the preview; the arrow keys do the same. */
export function NeighborLinks({
  organization,
  assetId,
  listing,
}: {
  organization: Organization;
  assetId: string;
  listing: FileParams;
}) {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { previous, next } = useNeighbors(organization, assetId, listing);
  const { slug, id: orgId } = organization;

  useEffect(() => {
    for (const id of [previous, next]) {
      if (id) {
        queryClient.query({ ...assetOptions(orgId, id), staleTime: FRESH_MS }).catch(noop);
      }
    }
  }, [queryClient, orgId, previous, next]);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      const target = { ArrowLeft: previous, ArrowRight: next }[event.key];
      if (!target || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
      if (event.target instanceof Element && event.target.closest(KEEPS_ARROWS)) return;
      event.preventDefault();
      void navigate({
        to: "/app/$orgSlug/assets/$assetId",
        params: { orgSlug: slug, assetId: target },
        search: { ...listing, t: undefined },
        replace: true,
      });
    };
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [navigate, slug, listing, previous, next]);

  const arrow = (target: string | null | undefined, label: string, side: string, icon: ReactNode) =>
    target && (
      <Link
        to="/app/$orgSlug/assets/$assetId"
        params={{ orgSlug: slug, assetId: target }}
        search={{ ...listing, t: undefined }}
        replace
        aria-label={label}
        className={`${ARROW} ${side}`}
      >
        {icon}
      </Link>
    );
  return (
    <>
      {arrow(
        previous,
        t("asset.previous"),
        "left-2 lg:left-0",
        <ChevronLeft aria-hidden className="size-4" />,
      )}
      {arrow(
        next,
        t("asset.next"),
        "right-2 lg:right-0",
        <ChevronRight aria-hidden className="size-4" />,
      )}
    </>
  );
}
