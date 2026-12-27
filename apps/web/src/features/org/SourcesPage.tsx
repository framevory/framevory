import { useParams } from "@tanstack/react-router";
import { useTranslation } from "react-i18next";

import { Alert, PageHeader, Spinner } from "../../components/ui";
import { useOrganization } from "../../lib/session";
import { ConnectResult, UpstreamGroups } from "./CloudSources";
import { ExternalSources } from "./ExternalSources";
import { UploadStorageCard } from "./UploadStorage";

/** Upload storage and external sources of an organization; admins only. */
export function SourcesPage() {
  const { t } = useTranslation();
  const { orgSlug } = useParams({ from: "/org-admin/$orgSlug/sources" });
  const { organization, isPending } = useOrganization(orgSlug);
  if (isPending) return <Spinner label={t("common.loading")} />;
  if (!organization) return <Alert>{t("errors.not_found")}</Alert>;
  if (organization.role !== "admin") return <Alert>{t("errors.forbidden")}</Alert>;
  return (
    <>
      <PageHeader title={t("sources.title", { organization: organization.name })} />
      <div className="space-y-6">
        <ConnectResult />
        <UploadStorageCard orgId={organization.id} />
        <ExternalSources orgId={organization.id} />
        <UpstreamGroups orgId={organization.id} />
      </div>
    </>
  );
}
