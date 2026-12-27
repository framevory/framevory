import { useParams } from "@tanstack/react-router";
import { Star } from "lucide-react";
import { useTranslation } from "react-i18next";

import { EmptyState, PageHeader } from "../../components/ui";
import { api, unwrap } from "../../lib/api/client";
import { AssetFeed, PAGE_SIZE } from "../library/AssetFeed";
import { OrgPage } from "../library/OrgPage";

/** The member's own favorite assets. */
export function FavoritesPage() {
  const { t } = useTranslation();
  const { orgSlug } = useParams({ from: "/app/$orgSlug/favorites" });
  return (
    <OrgPage orgSlug={orgSlug}>
      {(organization) => (
        <>
          <PageHeader title={t("nav.favorites")} />
          <AssetFeed
            organization={organization}
            queryKey={["assets", organization.id, "favorites"]}
            listing={{ in: "favorites" }}
            label={t("nav.favorites")}
            removal={{
              list: "favorites",
              remove: (assetIds) =>
                unwrap(
                  api.POST("/api/v1/orgs/{org_id}/favorites/remove", {
                    params: { path: { org_id: organization.id } },
                    body: { asset_ids: assetIds },
                  }),
                ),
            }}
            load={(cursor, signal) =>
              unwrap(
                api.GET("/api/v1/orgs/{org_id}/favorites", {
                  params: {
                    path: { org_id: organization.id },
                    query: { limit: PAGE_SIZE, cursor },
                  },
                  signal,
                }),
              )
            }
            empty={
              <EmptyState
                icon={<Star aria-hidden className="size-6" />}
                title={t("favorites.emptyTitle")}
              >
                {t("favorites.empty")}
              </EmptyState>
            }
          />
        </>
      )}
    </OrgPage>
  );
}
