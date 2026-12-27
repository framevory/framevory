import { useParams } from "@tanstack/react-router";
import { ImageIcon } from "lucide-react";
import { useTranslation } from "react-i18next";

import { EmptyState, PageHeader } from "../../components/ui";
import { api, unwrap } from "../../lib/api/client";
import type { Organization } from "../../lib/session";
import { AssetFeed, PAGE_SIZE } from "./AssetFeed";
import { OrgPage } from "./OrgPage";

/** The organization's library: every asset, newest first. */
export function LibraryPage() {
  const { orgSlug } = useParams({ from: "/app/$orgSlug/library" });
  return (
    <OrgPage orgSlug={orgSlug}>{(organization) => <Library organization={organization} />}</OrgPage>
  );
}

/** Title and the assets. */
function Library({ organization }: { organization: Organization }) {
  const { t } = useTranslation();
  return (
    <>
      <PageHeader title={t("nav.library")} />
      <AssetFeed
        organization={organization}
        queryKey={["assets", organization.id, "all"]}
        label={t("nav.library")}
        load={(cursor, signal) =>
          unwrap(
            api.GET("/api/v1/orgs/{org_id}/assets", {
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
            icon={<ImageIcon aria-hidden className="size-6" />}
            title={t("home.emptyLibraryTitle")}
          >
            {t("home.emptyLibrary", { role: t(`roles.${organization.role}`) })}
          </EmptyState>
        }
      />
    </>
  );
}
