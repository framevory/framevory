import { useParams } from "@tanstack/react-router";
import { useTranslation } from "react-i18next";

import { AuditTable } from "../../components/AuditTable";
import { Alert, Card, PageHeader, Spinner } from "../../components/ui";
import { api, unwrap } from "../../lib/api/client";
import { useOrganization } from "../../lib/session";

/** Audit log of one organization, for its admins. */
export function OrgAuditPage() {
  const { t } = useTranslation();
  const { orgSlug } = useParams({ from: "/org-admin/$orgSlug/audit" });
  const { organization, isPending } = useOrganization(orgSlug);
  if (isPending) return <Spinner label={t("common.loading")} />;
  if (!organization) return <Alert>{t("errors.not_found")}</Alert>;
  return (
    <>
      <PageHeader title={t("audit.orgTitle", { organization: organization.name })} />
      <Card>
        <AuditTable
          queryKey={["org-audit", organization.id]}
          load={(cursor) =>
            unwrap(
              api.GET("/api/v1/orgs/{org_id}/audit", {
                params: { path: { org_id: organization.id }, query: { cursor } },
              }),
            )
          }
        />
      </Card>
    </>
  );
}
