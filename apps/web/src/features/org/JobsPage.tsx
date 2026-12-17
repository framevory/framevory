import { useInfiniteQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { useParams } from "@tanstack/react-router";
import { useTranslation } from "react-i18next";

import { Alert, Button, Card, PageHeader, Spinner } from "../../components/ui";
import { api, unwrap } from "../../lib/api/client";
import { errorMessage } from "../../lib/errors";
import { formatDateTime } from "../../lib/format";
import type { Organization } from "../../lib/session";
import { OrgPage } from "../library/OrgPage";

const PAGE_SIZE = 50;
const POLL_MS = 5000;

const ACTIVE_STATES = new Set(["pending", "running", "retry_wait"]);

/** Background jobs of the organization; admins retry failed ones and cancel active ones. */
export function JobsPage() {
  const { orgSlug } = useParams({ from: "/org-admin/$orgSlug/jobs" });
  return (
    <OrgPage orgSlug={orgSlug}>{(organization) => <Jobs organization={organization} />}</OrgPage>
  );
}

/** Table of jobs, newest first. */
function Jobs({ organization }: { organization: Organization }) {
  const { t, i18n } = useTranslation();
  const queryClient = useQueryClient();
  const orgId = organization.id;
  const jobs = useInfiniteQuery({
    queryKey: ["jobs", orgId, "all"],
    initialPageParam: undefined as string | undefined,
    queryFn: ({ pageParam, signal }) =>
      unwrap(
        api.GET("/api/v1/orgs/{org_id}/jobs", {
          params: { path: { org_id: orgId }, query: { limit: PAGE_SIZE, cursor: pageParam } },
          signal,
        }),
      ),
    getNextPageParam: (page) => page.next_cursor ?? undefined,
    refetchInterval: POLL_MS,
  });
  const retry = useMutation({
    mutationFn: (jobId: string) =>
      unwrap(
        api.POST("/api/v1/orgs/{org_id}/jobs/{job_id}/retry", {
          params: { path: { org_id: orgId, job_id: jobId } },
        }),
      ),
    onSettled: () => queryClient.invalidateQueries({ queryKey: ["jobs", orgId] }),
  });
  const cancel = useMutation({
    mutationFn: (jobId: string) =>
      unwrap(
        api.POST("/api/v1/orgs/{org_id}/jobs/{job_id}/cancel", {
          params: { path: { org_id: orgId, job_id: jobId } },
        }),
      ),
    onSettled: async () => {
      await queryClient.invalidateQueries({ queryKey: ["jobs", orgId] });
      await queryClient.invalidateQueries({ queryKey: ["assets", orgId] });
    },
  });
  if (organization.role !== "admin") return <Alert>{t("errors.forbidden")}</Alert>;
  const items = jobs.data?.pages.flatMap((page) => page.items) ?? [];
  return (
    <>
      <PageHeader title={t("nav.jobs")} />
      <div className="space-y-4">
        {jobs.isPending && <Spinner label={t("common.loading")} />}
        {jobs.isError && <Alert>{errorMessage(jobs.error, t)}</Alert>}
        {retry.isError && <Alert>{errorMessage(retry.error, t)}</Alert>}
        {cancel.isError && <Alert>{errorMessage(cancel.error, t)}</Alert>}
        {jobs.data && items.length === 0 && (
          <Card>
            <p className="text-sm text-neutral-600 dark:text-neutral-300">{t("jobs.none")}</p>
          </Card>
        )}
        {items.length > 0 && (
          <Card>
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <caption className="sr-only">{t("nav.jobs")}</caption>
                <thead className="text-xs uppercase text-neutral-500">
                  <tr>
                    <th scope="col" className="py-2 pr-4">
                      {t("jobs.kind")}
                    </th>
                    <th scope="col" className="py-2 pr-4">
                      {t("jobs.state")}
                    </th>
                    <th scope="col" className="py-2 pr-4">
                      {t("jobs.created")}
                    </th>
                    <th scope="col" className="py-2">
                      <span className="sr-only">{t("sharing.actions")}</span>
                    </th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-neutral-200 dark:divide-neutral-800">
                  {items.map((job) => (
                    <tr key={job.id}>
                      <td className="py-2 pr-4">
                        {t(`jobs.kinds.${job.kind}`, { defaultValue: job.kind })}
                      </td>
                      <td className="py-2 pr-4">
                        {t(`jobs.states.${job.state}`)}
                        {job.error_code && (
                          <span className="block text-xs text-red-700 dark:text-red-300">
                            {t(`errors.${job.error_code}`, { defaultValue: job.error_code })}
                          </span>
                        )}
                      </td>
                      <td className="py-2 pr-4">{formatDateTime(job.created_at, i18n.language)}</td>
                      <td className="py-2 text-right">
                        {job.state === "failed" && (
                          <Button
                            variant="secondary"
                            busy={retry.isPending && retry.variables === job.id}
                            onClick={() => {
                              retry.mutate(job.id);
                            }}
                          >
                            {t("jobs.retry")}
                          </Button>
                        )}
                        {ACTIVE_STATES.has(job.state) && (
                          <Button
                            variant="secondary"
                            busy={cancel.isPending && cancel.variables === job.id}
                            aria-label={t("jobs.cancelKind", {
                              kind: t(`jobs.kinds.${job.kind}`, { defaultValue: job.kind }),
                            })}
                            onClick={() => {
                              cancel.mutate(job.id);
                            }}
                          >
                            {t("jobs.cancel")}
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
        {jobs.hasNextPage && (
          <div className="flex justify-center">
            <Button
              variant="secondary"
              busy={jobs.isFetchingNextPage}
              onClick={() => void jobs.fetchNextPage()}
            >
              {t("common.loadMore")}
            </Button>
          </div>
        )}
      </div>
    </>
  );
}
