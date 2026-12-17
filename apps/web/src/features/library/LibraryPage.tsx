import { useNavigate, useParams } from "@tanstack/react-router";
import { ImageIcon } from "lucide-react";
import { useTranslation } from "react-i18next";

import { EmptyState, PageHeader } from "../../components/ui";
import { api, unwrap } from "../../lib/api/client";
import type { Organization } from "../../lib/session";
import { SearchBox } from "../search/SearchBox";
import { UploadButtons } from "../uploads/UploadButtons";
import { UploadList } from "../uploads/UploadList";
import { AssetFeed, PAGE_SIZE } from "./AssetFeed";
import { OrgPage } from "./OrgPage";

/** The organization's library: uploads and every asset, newest first. */
export function LibraryPage() {
  const { orgSlug } = useParams({ from: "/app/$orgSlug/library" });
  return (
    <OrgPage orgSlug={orgSlug}>{(organization) => <Library organization={organization} />}</OrgPage>
  );
}

/** Header with the upload button, the upload queue and the assets. */
function Library({ organization }: { organization: Organization }) {
  const { t } = useTranslation();
  const navigate = useNavigate();
  return (
    <>
      <PageHeader
        title={t("nav.library")}
        actions={organization.role !== "viewer" && <UploadButtons orgId={organization.id} />}
      />
      <div className="space-y-6">
        <SearchBox
          onSearch={(text) =>
            void navigate({
              to: "/app/$orgSlug/search",
              params: { orgSlug: organization.slug },
              search: { q: text || undefined },
            })
          }
        />
        <UploadList orgId={organization.id} />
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
              icon={<ImageIcon aria-hidden className="size-10 text-neutral-400" />}
              title={t("home.emptyLibraryTitle")}
            >
              {t("home.emptyLibrary", { role: t(`roles.${organization.role}`) })}
            </EmptyState>
          }
        />
      </div>
    </>
  );
}
