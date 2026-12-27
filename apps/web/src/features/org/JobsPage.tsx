import { useInfiniteQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { useParams } from "@tanstack/react-router";
import { ListChecks } from "lucide-react";
import { useTranslation } from "react-i18next";

import { Table } from "../../components/Table";
import { Alert, Button, Card, EmptyState, PageHeader, Spinner } from "../../components/ui";
import { api, unwrap } from "../../lib/api/client";
import { errorMessage } from "../../lib/errors";
import { formatDateTime } from "../../lib/format";
import type { Organization } from "../../lib/session";
import { OrgPage } from "../library/OrgPage";
import { JobState } from "./JobState";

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
          <EmptyState icon={<ListChecks aria-hidden className="size-6" />} title={t("jobs.none")} />
        )}
        {items.length > 0 && (
          <Card flush>
            <Table
              caption={t("nav.jobs")}
              columns={[
                { key: "kind", label: t("jobs.kind") },
                { key: "state", label: t("jobs.state") },
                { key: "created", label: t("jobs.created") },
                { key: "actions", label: t("sharing.actions"), hidden: true },
              ]}
            >
              {items.map((job) => (
                <tr key={job.id}>
                  <td className="text-ink">
                    {t(`jobs.kinds.${job.kind}`, { defaultValue: job.kind })}
                  </td>
                  <td>
                    <JobState job={job} />
                  </td>
                  <td className="whitespace-nowrap">
                    {formatDateTime(job.created_at, i18n.language)}
                  </td>
                  <td className="text-right">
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
            </Table>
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
