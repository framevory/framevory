import { useInfiniteQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { Link, useParams } from "@tanstack/react-router";
import { Copy } from "lucide-react";
import { useTranslation } from "react-i18next";

import { Alert, Button, Card, PageHeader, Spinner } from "../../components/ui";
import { api, type Schemas, unwrap } from "../../lib/api/client";
import { errorMessage } from "../../lib/errors";
import { type Organization, useOrganization } from "../../lib/session";
import type { Asset } from "./assets";
import { AssetThumbnail } from "./AssetThumbnail";

type Duplicate = Schemas["DuplicateOut"];

const PAGE_SIZE = 20;

/** Pairs of assets that look like the same picture. */
export function DuplicatesPage() {
  const { t } = useTranslation();
  const { orgSlug } = useParams({ from: "/app/$orgSlug/duplicates" });
  const { organization, isPending } = useOrganization(orgSlug);
  if (isPending) return <Spinner label={t("common.loading")} />;
  if (!organization) return <Alert>{t("errors.not_found")}</Alert>;
  return <Duplicates organization={organization} />;
}

/** Open duplicate candidates with a dismiss action for editors. */
function Duplicates({ organization }: { organization: Organization }) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const queryKey = ["duplicates", organization.id];
  const duplicates = useInfiniteQuery({
    queryKey,
    initialPageParam: undefined as string | undefined,
    queryFn: ({ pageParam, signal }) =>
      unwrap(
        api.GET("/api/v1/orgs/{org_id}/duplicates", {
          params: {
            path: { org_id: organization.id },
            query: { limit: PAGE_SIZE, cursor: pageParam },
          },
          signal,
        }),
      ),
    getNextPageParam: (page) => page.next_cursor ?? undefined,
  });
  const dismiss = useMutation({
    mutationFn: (candidateId: string) =>
      unwrap(
        api.POST("/api/v1/orgs/{org_id}/duplicates/{candidate_id}/dismiss", {
          params: { path: { org_id: organization.id, candidate_id: candidateId } },
        }),
      ),
    onSettled: () => queryClient.invalidateQueries({ queryKey }),
  });
  const canDismiss = organization.role !== "viewer";

  return (
    <>
      <PageHeader title={t("duplicates.title")} />
      <div className="space-y-4">
        <p className="max-w-2xl text-sm text-neutral-600 dark:text-neutral-300">
          {t("duplicates.intro")}
        </p>
        {dismiss.isError && <Alert>{errorMessage(dismiss.error, t)}</Alert>}
        {duplicates.isPending ? (
          <Spinner label={t("common.loading")} />
        ) : duplicates.isError ? (
          <Alert>{errorMessage(duplicates.error, t)}</Alert>
        ) : (
          <DuplicateList
            organization={organization}
            items={duplicates.data.pages.flatMap((page) => page.items)}
            onDismiss={
              canDismiss
                ? (id) => {
                    dismiss.mutate(id);
                  }
                : undefined
            }
            dismissing={dismiss.isPending ? dismiss.variables : undefined}
          />
        )}
        {duplicates.hasNextPage && (
          <div className="flex justify-center">
            <Button
              variant="secondary"
              busy={duplicates.isFetchingNextPage}
              onClick={() => void duplicates.fetchNextPage()}
            >
              {t("library.loadMore")}
            </Button>
          </div>
        )}
      </div>
    </>
  );
}

/** List of pairs, or a note when there are none. */
function DuplicateList({
  organization,
  items,
  onDismiss,
  dismissing,
}: {
  organization: Organization;
  items: Duplicate[];
  onDismiss?: (id: string) => void;
  dismissing?: string;
}) {
  const { t } = useTranslation();
  if (items.length === 0) {
    return (
      <Card>
        <div className="flex flex-col items-center gap-3 py-10 text-center">
          <Copy aria-hidden className="size-10 text-neutral-400" />
          <p className="text-sm text-neutral-600 dark:text-neutral-300">{t("duplicates.empty")}</p>
        </div>
      </Card>
    );
  }
  return (
    <ul className="space-y-4">
      {items.map((pair) => (
        <li
          key={pair.id}
          className="rounded-lg bg-white p-4 shadow-sm ring-1 ring-neutral-200 dark:bg-neutral-900 dark:ring-neutral-800"
        >
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <span className="text-sm font-medium">{t(`duplicates.kinds.${pair.kind}`)}</span>
            {onDismiss && (
              <Button
                variant="secondary"
                busy={dismissing === pair.id}
                aria-label={t("duplicates.dismissPair", {
                  first: pair.first.name,
                  second: pair.second.name,
                })}
                onClick={() => {
                  onDismiss(pair.id);
                }}
              >
                {t("duplicates.dismiss")}
              </Button>
            )}
          </div>
          <div className="grid max-w-xl grid-cols-2 gap-4">
            <PairAsset organization={organization} asset={pair.first} />
            <PairAsset organization={organization} asset={pair.second} />
          </div>
        </li>
      ))}
    </ul>
  );
}

/** One side of a pair, linked to its detail page. */
function PairAsset({ organization, asset }: { organization: Organization; asset: Asset }) {
  return (
    <Link
      to="/app/$orgSlug/assets/$assetId"
      params={{ orgSlug: organization.slug, assetId: asset.id }}
      className="block rounded-md focus-visible:outline-2 focus-visible:outline-indigo-600"
    >
      <AssetThumbnail asset={asset} />
      <span className="mt-2 block truncate text-sm">{asset.name}</span>
    </Link>
  );
}
