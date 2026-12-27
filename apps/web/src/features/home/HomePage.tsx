import { useQuery } from "@tanstack/react-query";
import { Link, useParams } from "@tanstack/react-router";
import { CalendarDays, ImageIcon } from "lucide-react";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";

import { Alert, EmptyState, PageHeader, Spinner } from "../../components/ui";
import { api, unwrap } from "../../lib/api/client";
import { errorMessage } from "../../lib/errors";
import { useCanDownload } from "../../lib/policies";
import type { Organization } from "../../lib/session";
import { CollectionCard } from "../collections/CollectionCard";
import { type Event, eventFacts } from "../events/events";
import { AlbumGrid } from "../library/Albums";
import type { Asset } from "../library/assets";
import { AssetTile } from "../library/AssetTile";
import type { FileParams } from "../library/listing";
import { OrgPage } from "../library/OrgPage";

const ROW_LENGTH = 5;
const MORE_LINK = "text-sm font-medium text-muted hover:text-ink hover:underline";

/** Start page of an organization: recent work, favorites, collections and events. */
export function HomePage() {
  const { orgSlug } = useParams({ from: "/app/$orgSlug/home" });
  return (
    <OrgPage orgSlug={orgSlug}>{(organization) => <Home organization={organization} />}</OrgPage>
  );
}

/** Titled part of the page with a link to the full list. */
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
    <section className="min-w-0 space-y-3">
      <div className="flex items-baseline justify-between gap-4">
        <h2 className="text-section text-ink">{title}</h2>
        {more}
      </div>
      {children}
    </section>
  );
}

/** One row of assets; small screens show the first ones. */
function AssetRow({
  organization,
  assets,
  listing,
}: {
  organization: Organization;
  assets: Asset[];
  listing?: FileParams;
}) {
  const canDownload = useCanDownload(organization);
  return (
    <ul className="grid grid-cols-2 gap-4.5 sm:grid-cols-3 xl:grid-cols-5">
      {assets.slice(0, ROW_LENGTH).map((asset) => (
        <li key={asset.id} className="sm:max-xl:nth-[n+4]:hidden max-sm:nth-[n+5]:hidden">
          <AssetTile
            asset={asset}
            organization={organization}
            listing={listing}
            download={canDownload}
          />
        </li>
      ))}
    </ul>
  );
}

/** Events with their first day beside the name. */
function EventList({ organization, events }: { organization: Organization; events: Event[] }) {
  const { t, i18n } = useTranslation();
  const month = new Intl.DateTimeFormat(i18n.language, { month: "short", timeZone: "UTC" });
  const day = new Intl.DateTimeFormat(i18n.language, { day: "2-digit", timeZone: "UTC" });
  return (
    <ul className="divide-y divide-line border-t border-line">
      {events.map((event) => {
        const start = event.starts_at ? new Date(event.starts_at) : undefined;
        return (
          <li key={event.id} className="relative flex items-center gap-4 py-3">
            <div aria-hidden className="w-10 shrink-0 text-center leading-tight">
              {start ? (
                <>
                  <p className="text-section tabular-nums text-ink">{day.format(start)}</p>
                  <p className="text-xs text-muted">{month.format(start)}</p>
                </>
              ) : (
                <CalendarDays className="mx-auto size-5 text-muted" />
              )}
            </div>
            <div className="min-w-0">
              <p className="truncate text-sm font-medium text-ink">
                <Link
                  to="/app/$orgSlug/events/$eventId"
                  params={{ orgSlug: organization.slug, eventId: event.id }}
                  className="after:absolute after:inset-0 hover:underline"
                >
                  {event.name}
                </Link>
              </p>
              <p className="truncate text-xs text-muted">{eventFacts(event, t, i18n.language)}</p>
            </div>
          </li>
        );
      })}
    </ul>
  );
}

/** Load the start page and show its sections. */
function Home({ organization }: { organization: Organization }) {
  const { t } = useTranslation();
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
      <PageHeader title={t("nav.home")} />
      <div className="space-y-10">
        {home.isPending && <Spinner label={t("common.loading")} />}
        {home.isError && <Alert>{errorMessage(home.error, t)}</Alert>}
        {home.data && (
          <>
            {editor && home.data.suggestion_count > 0 && (
              <Alert tone="info">
                {t("home.suggestions", { count: home.data.suggestion_count })}{" "}
                <Link
                  to="/app/$orgSlug/events"
                  params={params}
                  search={{ status: "suggested" }}
                  className="font-medium underline underline-offset-2"
                >
                  {t("home.review")}
                </Link>
              </Alert>
            )}
            {home.data.recent.length === 0 ? (
              <EmptyState
                icon={<ImageIcon aria-hidden className="size-6" />}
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
                <AssetRow
                  organization={organization}
                  assets={home.data.favorites}
                  listing={{ in: "favorites" }}
                />
              </Section>
            )}
            <div className="grid gap-x-8 gap-y-10 lg:grid-cols-3">
              {home.data.collections.length > 0 && (
                <div className="lg:col-span-2">
                  <Section
                    title={t("nav.collections")}
                    more={
                      <Link to="/app/$orgSlug/collections" params={params} className={MORE_LINK}>
                        {t("home.allCollections")}
                      </Link>
                    }
                  >
                    <AlbumGrid label={t("nav.collections")} columns="grid-cols-2 md:grid-cols-3">
                      {home.data.collections.map((collection) => (
                        <CollectionCard
                          key={collection.id}
                          collection={collection}
                          organization={organization}
                        />
                      ))}
                    </AlbumGrid>
                  </Section>
                </div>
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
                  <EventList organization={organization} events={home.data.events} />
                </Section>
              )}
            </div>
          </>
        )}
      </div>
    </>
  );
}
