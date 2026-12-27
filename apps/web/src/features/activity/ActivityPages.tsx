import { Link, useParams, useSearch } from "@tanstack/react-router";
import { useTranslation } from "react-i18next";

import { TAB, TAB_MATCH, Tabs } from "../../components/Tabs";
import { Alert, PageHeader } from "../../components/ui";
import { api, unwrap } from "../../lib/api/client";
import type { Organization } from "../../lib/session";
import { OrgPage } from "../library/OrgPage";
import { AuditTable } from "./AuditTable";
import { InstanceJobs } from "./InstanceJobs";
import { JobsTable } from "./JobsTable";

export interface ActivitySearch {
  view?: "audit";
}

/** Keep only the known view of an activity page. */
export function activitySearch(search: Record<string, unknown>): ActivitySearch {
  return search.view === "audit" ? { view: "audit" } : {};
}

/** Background jobs and audit log of an organization, for its admins. */
export function ActivityPage() {
  const { orgSlug } = useParams({ from: "/org-admin/$orgSlug/activity" });
  return (
    <OrgPage orgSlug={orgSlug}>
      {(organization) => <OrganizationActivity organization={organization} />}
    </OrgPage>
  );
}

/** The two views of one organization. */
function OrganizationActivity({ organization }: { organization: Organization }) {
  const { t } = useTranslation();
  const { view } = useSearch({ from: "/org-admin/$orgSlug/activity" });
  if (organization.role !== "admin") return <Alert>{t("errors.forbidden")}</Alert>;
  const link = {
    to: "/org-admin/$orgSlug/activity",
    params: { orgSlug: organization.slug },
    className: TAB,
    activeOptions: TAB_MATCH,
  } as const;
  return (
    <>
      <PageHeader title={t("nav.activity")} />
      <div className="space-y-6">
        <Tabs label={t("activity.views")}>
          <Link {...link} search={{}}>
            {t("activity.jobs")}
          </Link>
          <Link {...link} search={{ view: "audit" }}>
            {t("activity.audit")}
          </Link>
        </Tabs>
        {view === "audit" ? (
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
        ) : (
          <JobsTable orgId={organization.id} />
        )}
      </div>
    </>
  );
}

/** Background jobs and audit log of the whole server, for instance admins. */
export function AdminActivityPage() {
  const { t } = useTranslation();
  const { view } = useSearch({ from: "/admin/activity" });
  const link = { to: "/admin/activity", className: TAB, activeOptions: TAB_MATCH } as const;
  return (
    <>
      <PageHeader title={t("activity.instanceTitle")} />
      <div className="space-y-6">
        <Tabs label={t("activity.views")}>
          <Link {...link} search={{}}>
            {t("activity.jobs")}
          </Link>
          <Link {...link} search={{ view: "audit" }}>
            {t("activity.audit")}
          </Link>
        </Tabs>
        {view === "audit" ? (
          <AuditTable
            queryKey={["instance-audit"]}
            load={(cursor) =>
              unwrap(api.GET("/api/v1/admin/audit", { params: { query: { cursor } } }))
            }
          />
        ) : (
          <InstanceJobs />
        )}
      </div>
    </>
  );
}
