import { useParams } from "@tanstack/react-router";
import { useTranslation } from "react-i18next";

import { AuditTable } from "../../components/AuditTable";
import { Alert, PageHeader, Spinner } from "../../components/ui";
import { api, unwrap } from "../../lib/api/client";
import { useOrganization } from "../../lib/session";
import { RecentJobs } from "./RecentJobs";

/** Recent background jobs and the audit events of one organization, for its admins. */
export function OrgAuditPage() {
  const { t } = useTranslation();
  const { orgSlug } = useParams({ from: "/org-admin/$orgSlug/audit" });
  const { organization, isPending } = useOrganization(orgSlug);
  if (isPending) return <Spinner label={t("common.loading")} />;
  if (!organization) return <Alert>{t("errors.not_found")}</Alert>;
  if (organization.role !== "admin") return <Alert>{t("errors.forbidden")}</Alert>;
  return (
    <>
      <PageHeader title={t("nav.orgAudit")} />
      <div className="space-y-8">
        <RecentJobs organization={organization} />
        <section className="space-y-3">
          <h2 className="text-section text-ink">{t("audit.events")}</h2>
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
        </section>
      </div>
    </>
  );
}
