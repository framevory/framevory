import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate, useParams } from "@tanstack/react-router";
import { ImageIcon, WandSparkles } from "lucide-react";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";

import { Alert, EmptyState, PageHeader, Spinner } from "../../components/ui";
import { api, unwrap } from "../../lib/api/client";
import { errorMessage } from "../../lib/errors";
import { useCanDownload } from "../../lib/policies";
import type { Organization } from "../../lib/session";
import { CollectionCard } from "../collections/CollectionCard";
import { EventCard } from "../events/EventCard";
import { AlbumGrid } from "../library/Albums";
import type { Asset } from "../library/assets";
import { AssetTile } from "../library/AssetTile";
import { OrgPage } from "../library/OrgPage";
import { SearchBox } from "../search/SearchBox";
import { UploadButtons } from "../uploads/UploadButtons";
import { UploadList } from "../uploads/UploadList";

const MORE_LINK = "text-sm font-medium text-indigo-600 hover:underline dark:text-indigo-400";

/** Dashboard of an organization: search, recent work, favorites, collections and events. */
export function HomePage() {
  const { orgSlug } = useParams({ from: "/app/$orgSlug/home" });
  return (
    <OrgPage orgSlug={orgSlug}>{(organization) => <Home organization={organization} />}</OrgPage>
  );
}

/** Titled part of the dashboard with a link to the full list. */
function Section({
  title,
  more,
  children,
}: {
  title: string;
  more: ReactNode;
  children: ReactNode;
}) {
  return (
    <section className="space-y-3">
      <div className="flex items-baseline justify-between gap-4">
        <h2 className="text-lg font-semibold">{title}</h2>
        {more}
      </div>
      {children}
    </section>
  );
}

/** Few assets in a plain grid. */
function AssetRow({ organization, assets }: { organization: Organization; assets: Asset[] }) {
  const canDownload = useCanDownload(organization);
  return (
    <ul className="grid grid-cols-2 gap-4 sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-6">
      {assets.map((asset) => (
        <li key={asset.id}>
          <AssetTile asset={asset} organization={organization} download={canDownload} />
        </li>
      ))}
    </ul>
  );
}

/** Load the dashboard and show its sections. */
function Home({ organization }: { organization: Organization }) {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const params = { orgSlug: organization.slug };
  const editor = organization.role !== "viewer";
  const home = useQuery({
    queryKey: ["home", organization.id],
    queryFn: ({ signal }) =>
      unwrap(
        api.GET("/api/v1/orgs/{org_id}/home", {
          params: { path: { org_id: organization.id } },
          signal,
        }),
      ),
  });
  return (
    <>
      <PageHeader
        title={organization.name}
        actions={editor && <UploadButtons orgId={organization.id} />}
      />
      <div className="space-y-8">
        <SearchBox
          onSearch={(text) =>
            void navigate({
              to: "/app/$orgSlug/search",
              params,
              search: { q: text || undefined },
            })
          }
        />
        <UploadList orgId={organization.id} />
        {home.isPending && <Spinner label={t("common.loading")} />}
        {home.isError && <Alert>{errorMessage(home.error, t)}</Alert>}
        {home.data && (
          <>
            {editor && home.data.suggestion_count > 0 && (
              <Alert tone="info">
                <span className="inline-flex flex-wrap items-center gap-2">
                  <WandSparkles aria-hidden className="size-4" />
                  {t("home.suggestions", { count: home.data.suggestion_count })}
                  <Link
                    to="/app/$orgSlug/events"
                    params={params}
                    search={{ status: "suggested" }}
                    className="font-semibold underline"
                  >
                    {t("home.review")}
                  </Link>
                </span>
              </Alert>
            )}
            {home.data.recent.length === 0 ? (
              <EmptyState
                icon={<ImageIcon aria-hidden className="size-10 text-neutral-400" />}
                title={t("home.emptyLibraryTitle")}
              >
                {t("home.emptyLibrary", { role: t(`roles.${organization.role}`) })}
              </EmptyState>
            ) : (
              <Section
                title={t("home.recent")}
                more={
                  <Link to="/app/$orgSlug/library" params={params} className={MORE_LINK}>
                    {t("home.openLibrary")}
                  </Link>
                }
              >
                <AssetRow organization={organization} assets={home.data.recent} />
              </Section>
            )}
            {home.data.favorites.length > 0 && (
              <Section
                title={t("nav.favorites")}
                more={
                  <Link to="/app/$orgSlug/favorites" params={params} className={MORE_LINK}>
                    {t("home.allFavorites")}
                  </Link>
                }
              >
                <AssetRow organization={organization} assets={home.data.favorites} />
              </Section>
            )}
            {home.data.collections.length > 0 && (
              <Section
                title={t("nav.collections")}
                more={
                  <Link to="/app/$orgSlug/collections" params={params} className={MORE_LINK}>
                    {t("home.allCollections")}
                  </Link>
                }
              >
                <AlbumGrid label={t("nav.collections")}>
                  {home.data.collections.map((collection) => (
                    <CollectionCard
                      key={collection.id}
                      collection={collection}
                      organization={organization}
                    />
                  ))}
                </AlbumGrid>
              </Section>
            )}
            {home.data.events.length > 0 && (
              <Section
                title={t("nav.events")}
                more={
                  <Link to="/app/$orgSlug/events" params={params} className={MORE_LINK}>
                    {t("home.allEvents")}
                  </Link>
                }
              >
                <AlbumGrid label={t("nav.events")}>
                  {home.data.events.map((event) => (
                    <EventCard key={event.id} event={event} organization={organization} />
                  ))}
                </AlbumGrid>
              </Section>
            )}
          </>
        )}
      </div>
    </>
  );
}
