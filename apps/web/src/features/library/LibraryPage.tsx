import { useQuery } from "@tanstack/react-query";
import { useNavigate, useParams, useSearch } from "@tanstack/react-router";
import { ImageIcon, SearchX } from "lucide-react";
import { useTranslation } from "react-i18next";

import { ChoiceChip, RemovableChip, SortChip } from "../../components/Chips";
import { Button, EmptyState, PageHeader } from "../../components/ui";
import { api, unwrap } from "../../lib/api/client";
import type { Organization } from "../../lib/session";
import { useCollections } from "../collections/collections";
import { AssetFeed, PAGE_SIZE } from "./AssetFeed";
import { FilterChips } from "./FilterChips";
import { isFiltered, type LibraryParams, libraryQuery, SORTS } from "./listing";
import { OrgPage } from "./OrgPage";

const ROUTE = "/app/$orgSlug/library";

/** The library of the organization with its filters and the order. */
export function LibraryPage() {
  const { orgSlug } = useParams({ from: ROUTE });
  const params = useSearch({ from: ROUTE });
  return (
    <OrgPage orgSlug={orgSlug}>
      {(organization) => <Library organization={organization} params={params} />}
    </OrgPage>
  );
}

/** Title, number of files, filters and the files. */
function Library({ organization, params }: { organization: Organization; params: LibraryParams }) {
  const { t } = useTranslation();
  const navigate = useNavigate({ from: ROUTE });
  const show = (next: LibraryParams) => void navigate({ search: next });
  const query = libraryQuery(params);
  return (
    <>
      <PageHeader
        title={t("nav.library")}
        actions={<FileCount organization={organization} params={params} />}
      />
      <div className="space-y-5">
        <LibraryFilters organization={organization} params={params} onChange={show} />
        <AssetFeed
          key={JSON.stringify(query)}
          organization={organization}
          queryKey={["assets", organization.id, "all", query]}
          listing={params}
          label={t("nav.library")}
          load={(cursor, signal) =>
            unwrap(
              api.GET("/api/v1/orgs/{org_id}/assets", {
                params: {
                  path: { org_id: organization.id },
                  query: { ...query, limit: PAGE_SIZE, cursor },
                },
                signal,
              }),
            )
          }
          empty={
            isFiltered(params) ? (
              <EmptyState
                icon={<SearchX aria-hidden className="size-6" />}
                title={t("library.noMatchTitle")}
              >
                <p className="mb-4">{t("library.noMatch")}</p>
                <Button
                  variant="secondary"
                  onClick={() => {
                    show({ sort: params.sort });
                  }}
                >
                  {t("library.clearFilters")}
                </Button>
              </EmptyState>
            ) : (
              <EmptyState
                icon={<ImageIcon aria-hidden className="size-6" />}
                title={t("home.emptyLibraryTitle")}
              >
                {t("home.emptyLibrary", { role: t(`roles.${organization.role}`) })}
              </EmptyState>
            )
          }
        />
      </div>
    </>
  );
}

/** Number of files that the filters leave. */
function FileCount({
  organization,
  params,
}: {
  organization: Organization;
  params: LibraryParams;
}) {
  const { t, i18n } = useTranslation();
  const query = libraryQuery(params);
  const files = useQuery({
    queryKey: ["assets", organization.id, "count", query],
    queryFn: ({ signal }) =>
      unwrap(
        api.GET("/api/v1/orgs/{org_id}/assets/count", {
          params: { path: { org_id: organization.id }, query },
          signal,
        }),
      ),
  });
  if (!files.data) return null;
  const { count } = files.data;
  return (
    <p role="status" className="self-center text-sm tabular-nums text-muted">
      {t("library.files", { count, number: count.toLocaleString(i18n.language) })}
    </p>
  );
}

/** Filters of the library, with the order at the end of the row. */
function LibraryFilters({
  organization,
  params,
  onChange,
}: {
  organization: Organization;
  params: LibraryParams;
  onChange: (next: LibraryParams) => void;
}) {
  const { t } = useTranslation();
  const collections = useCollections(organization.id).data ?? [];
  const { status } = params;
  return (
    <div className="flex flex-wrap items-start justify-between gap-2">
      <FilterChips params={params} onChange={onChange}>
        {(collections.length > 0 || params.collection) && (
          <ChoiceChip
            label={t("library.collection")}
            value={params.collection}
            choices={collections.map(({ id, name }) => ({ value: id, label: name }))}
            onChange={(collection) => {
              onChange({ ...params, collection });
            }}
          />
        )}
        {status && (
          <RemovableChip
            label={t(`library.statuses.${status}`)}
            onRemove={() => {
              onChange({ ...params, status: undefined });
            }}
          />
        )}
      </FilterChips>
      <SortChip
        label={t("library.sort")}
        value={params.sort ?? "newest"}
        choices={SORTS.map((value) => ({ value, label: t(`library.sorts.${value}`) }))}
        onChange={(sort) => {
          onChange({ ...params, sort: sort === "newest" ? undefined : sort });
        }}
      />
    </div>
  );
}
