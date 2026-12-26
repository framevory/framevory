import { useMutation, useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { useTranslation } from "react-i18next";

import { Alert, Button, Card, Spinner } from "../../components/ui";
import { api, unwrap } from "../../lib/api/client";
import { errorMessage } from "../../lib/errors";
import { formatDateTime } from "../../lib/format";
import type { Organization } from "../../lib/session";
import { useRefresh } from "./sourceShared";

const LIMIT = 10;
const POLL_MS = 5000;

/** The latest background jobs, with a retry for failed ones and a link to all jobs. */
export function RecentJobs({ organization }: { organization: Organization }) {
  const { t, i18n } = useTranslation();
  const orgId = organization.id;
  const refresh = useRefresh(orgId);
  const jobs = useQuery({
    queryKey: ["jobs", orgId, "recent"],
    queryFn: ({ signal }) =>
      unwrap(
        api.GET("/api/v1/orgs/{org_id}/jobs", {
          params: { path: { org_id: orgId }, query: { limit: LIMIT } },
          signal,
        }),
      ),
    refetchInterval: POLL_MS,
  });
  const retry = useMutation({
    mutationFn: (jobId: string) =>
      unwrap(
        api.POST("/api/v1/orgs/{org_id}/jobs/{job_id}/retry", {
          params: { path: { org_id: orgId, job_id: jobId } },
        }),
      ),
    onSettled: refresh,
  });
  return (
    <Card
      title={t("jobs.title")}
      actions={
        <Link
          to="/org-admin/$orgSlug/jobs"
          params={{ orgSlug: organization.slug }}
          className="text-sm font-medium text-indigo-600 hover:underline dark:text-indigo-400"
        >
          {t("jobs.all")}
        </Link>
      }
    >
      {jobs.isPending && <Spinner label={t("common.loading")} />}
      {jobs.isError && <Alert>{errorMessage(jobs.error, t)}</Alert>}
      {retry.isError && <Alert>{errorMessage(retry.error, t)}</Alert>}
      {jobs.data?.items.length === 0 && (
        <p className="text-sm text-neutral-600 dark:text-neutral-300">{t("jobs.none")}</p>
      )}
      <ul className="divide-y divide-neutral-200 dark:divide-neutral-800">
        {jobs.data?.items.map((job) => (
          <li key={job.id} className="flex flex-wrap items-center gap-3 py-2 text-sm">
            <span className="min-w-0 flex-1 truncate">
              {t(`jobs.kinds.${job.kind}`, { defaultValue: job.kind })}
            </span>
            <span className="text-neutral-500">
              {formatDateTime(job.created_at, i18n.language)}
            </span>
            <span>
              {t(`jobs.states.${job.state}`)}
              {job.error_code &&
                ` (${t(`errors.${job.error_code}`, { defaultValue: job.error_code })})`}
            </span>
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
          </li>
        ))}
      </ul>
    </Card>
  );
}
