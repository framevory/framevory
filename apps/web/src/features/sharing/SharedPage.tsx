import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useParams } from "@tanstack/react-router";
import { Link2 } from "lucide-react";
import { useTranslation } from "react-i18next";

import { Alert, Button, Card, EmptyState, PageHeader, Spinner } from "../../components/ui";
import { api, unwrap } from "../../lib/api/client";
import { errorMessage } from "../../lib/errors";
import { formatDateTime } from "../../lib/format";
import type { Organization } from "../../lib/session";
import { OrgPage } from "../library/OrgPage";

/** Links shared with people outside the organization; admins see every link. */
export function SharedPage() {
  const { orgSlug } = useParams({ from: "/app/$orgSlug/shared" });
  return (
    <OrgPage orgSlug={orgSlug}>{(organization) => <Shares organization={organization} />}</OrgPage>
  );
}

/** Table of share links with their state and a revoke action. */
function Shares({ organization }: { organization: Organization }) {
  const { t, i18n } = useTranslation();
  const queryClient = useQueryClient();
  const shares = useQuery({
    queryKey: ["shares", organization.id],
    queryFn: ({ signal }) =>
      unwrap(
        api.GET("/api/v1/orgs/{org_id}/shares", {
          params: { path: { org_id: organization.id } },
          signal,
        }),
      ),
  });
  const revoke = useMutation({
    mutationFn: (shareId: string) =>
      unwrap(
        api.DELETE("/api/v1/orgs/{org_id}/shares/{share_id}", {
          params: { path: { org_id: organization.id, share_id: shareId } },
        }),
      ),
    onSettled: () => queryClient.invalidateQueries({ queryKey: ["shares", organization.id] }),
  });
  const locale = i18n.language;
  return (
    <>
      <PageHeader title={t("nav.shared")} />
      <div className="space-y-4">
        <p className="max-w-3xl text-sm text-neutral-600 dark:text-neutral-300">
          {organization.role === "admin" ? t("sharing.listAdmin") : t("sharing.listEditor")}
        </p>
        {shares.isPending && <Spinner label={t("common.loading")} />}
        {shares.isError && <Alert>{errorMessage(shares.error, t)}</Alert>}
        {revoke.isError && <Alert>{errorMessage(revoke.error, t)}</Alert>}
        {shares.data?.length === 0 && (
          <EmptyState
            icon={<Link2 aria-hidden className="size-10 text-neutral-400" />}
            title={t("sharing.emptyTitle")}
          >
            {t("sharing.empty")}
          </EmptyState>
        )}
        {shares.data && shares.data.length > 0 && (
          <Card>
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <caption className="sr-only">{t("nav.shared")}</caption>
                <thead className="text-xs uppercase text-neutral-500">
                  <tr>
                    <th scope="col" className="py-2 pr-4">
                      {t("sharing.target")}
                    </th>
                    <th scope="col" className="py-2 pr-4">
                      {t("sharing.status")}
                    </th>
                    <th scope="col" className="py-2 pr-4">
                      {t("sharing.expires")}
                    </th>
                    <th scope="col" className="py-2 pr-4">
                      {t("sharing.opens")}
                    </th>
                    <th scope="col" className="py-2 pr-4">
                      {t("sharing.protection")}
                    </th>
                    <th scope="col" className="py-2">
                      <span className="sr-only">{t("sharing.actions")}</span>
                    </th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-neutral-200 dark:divide-neutral-800">
                  {shares.data.map((share) => (
                    <tr key={share.id}>
                      <td className="py-2 pr-4">
                        <span className="font-medium">{share.target_name}</span>
                        <span className="block text-xs text-neutral-500">
                          {t(`sharing.targets.${share.target_type}`)}
                        </span>
                      </td>
                      <td className="py-2 pr-4">{t(`sharing.statuses.${share.status}`)}</td>
                      <td className="py-2 pr-4">{formatDateTime(share.expires_at, locale)}</td>
                      <td className="py-2 pr-4 tabular-nums">
                        {share.last_opened_at
                          ? t("sharing.opened", {
                              count: share.open_count,
                              date: formatDateTime(share.last_opened_at, locale),
                            })
                          : t("sharing.neverOpened")}
                      </td>
                      <td className="py-2 pr-4">
                        {[
                          share.has_password ? t("sharing.withPassword") : t("sharing.noPassword"),
                          share.allow_download ? t("sharing.downloads") : t("sharing.noDownloads"),
                        ].join(" · ")}
                      </td>
                      <td className="py-2 text-right">
                        {share.status === "active" && (
                          <Button
                            variant="secondary"
                            busy={revoke.isPending && revoke.variables === share.id}
                            aria-label={t("sharing.revokeName", { name: share.target_name })}
                            onClick={() => {
                              if (
                                globalThis.confirm(
                                  t("sharing.confirmRevoke", { name: share.target_name }),
                                )
                              )
                                revoke.mutate(share.id);
                            }}
                          >
                            {t("sharing.revoke")}
                          </Button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>
        )}
      </div>
    </>
  );
}
