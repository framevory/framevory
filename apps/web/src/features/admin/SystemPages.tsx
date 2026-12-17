import { useQuery } from "@tanstack/react-query";
import { CircleCheck, CircleMinus, CircleX } from "lucide-react";
import { useTranslation } from "react-i18next";
import { Link } from "@tanstack/react-router";

import { Alert, Button, Card, PageHeader, Spinner } from "../../components/ui";
import { api, type Schemas, unwrap } from "../../lib/api/client";
import { errorMessage } from "../../lib/errors";
import { formatDateTime } from "../../lib/format";

const POLL_MS = 15_000;

/** Icon of an AI route state. */
function RouteIcon({ status }: { status: Schemas["AiRouteOut"]["status"] }) {
  if (status === "ready") {
    return <CircleCheck aria-hidden className="size-5 text-green-600 dark:text-green-400" />;
  }
  if (status === "blocked") {
    return <CircleX aria-hidden className="size-5 text-red-600 dark:text-red-400" />;
  }
  return <CircleMinus aria-hidden className="size-5 text-neutral-400" />;
}

/** Instance AI defaults per task, read from the configuration without a provider call. */
function AiRoutes({ routes }: { routes: Schemas["AiRouteOut"][] }) {
  const { t } = useTranslation();
  return (
    <Card>
      <h2 className="text-base font-semibold">{t("system.aiTitle")}</h2>
      <ul className="mt-2 divide-y divide-neutral-200 text-sm dark:divide-neutral-800">
        {routes.map((route) => (
          <li key={route.task} className="flex flex-wrap items-center gap-x-4 gap-y-1 py-3">
            <RouteIcon status={route.status} />
            <span className="min-w-0 flex-1 font-medium">{t(`ai.tasks.${route.task}`)}</span>
            {route.provider && (
              <span className="text-neutral-600 dark:text-neutral-300">
                {t(`ai.providers.${route.provider}`)} · {route.model}
                {route.has_fallback && ` · ${t("system.withFallback")}`}
              </span>
            )}
            <span>{t(`system.aiStatuses.${route.status}`)}</span>
          </li>
        ))}
      </ul>
      <p className="mt-3 text-sm text-neutral-600 dark:text-neutral-300">
        {t("system.aiHint")}{" "}
        <Link
          to="/admin/providers"
          className="font-medium text-indigo-700 hover:underline dark:text-indigo-300"
        >
          {t("system.aiTest")}
        </Link>
      </p>
    </Card>
  );
}

/** Health of the database, Redis and managed storage. */
export function AdminHealthPage() {
  const { t } = useTranslation();
  const health = useQuery({
    queryKey: ["admin-health"],
    queryFn: ({ signal }) => unwrap(api.GET("/api/v1/admin/health", { signal })),
    refetchInterval: POLL_MS,
  });
  return (
    <>
      <PageHeader
        title={t("nav.health")}
        actions={
          <Button
            variant="secondary"
            busy={health.isFetching}
            onClick={() => void health.refetch()}
          >
            {t("system.checkAgain")}
          </Button>
        }
      />
      {health.isPending && <Spinner label={t("common.loading")} />}
      {health.isError && <Alert>{errorMessage(health.error, t)}</Alert>}
      {health.data && (
        <div className="space-y-4">
          <p className="text-sm text-neutral-600 dark:text-neutral-300">
            {t("system.version", { version: health.data.version })}
          </p>
          <Card>
            <ul className="divide-y divide-neutral-200 text-sm dark:divide-neutral-800">
              {health.data.checks.map((check) => (
                <li key={check.name} className="flex flex-wrap items-center gap-x-4 gap-y-1 py-3">
                  {check.status === "ok" ? (
                    <CircleCheck
                      aria-hidden
                      className="size-5 text-green-600 dark:text-green-400"
                    />
                  ) : (
                    <CircleX aria-hidden className="size-5 text-red-600 dark:text-red-400" />
                  )}
                  <span className="min-w-0 flex-1 font-medium">
                    {t(`system.checks.${check.name}`)}
                  </span>
                  <span>{t(`system.statuses.${check.status}`)}</span>
                  <span className="text-neutral-500 tabular-nums">
                    {t("system.latency", { ms: Math.round(check.latency_ms) })}
                  </span>
                  {check.error_code && (
                    <span className="basis-full text-red-700 dark:text-red-300">
                      {t(`system.errors.${check.error_code}`, {
                        defaultValue: t(`errors.${check.error_code}`, {
                          defaultValue: check.error_code,
                        }),
                      })}
                    </span>
                  )}
                </li>
              ))}
            </ul>
          </Card>
          <AiRoutes routes={health.data.ai} />
        </div>
      )}
    </>
  );
}

/** Job counts of the whole instance and recent failures, without job content. */
export function AdminJobsPage() {
  const { t, i18n } = useTranslation();
  const jobs = useQuery({
    queryKey: ["admin-jobs"],
    queryFn: ({ signal }) => unwrap(api.GET("/api/v1/admin/jobs", { signal })),
    refetchInterval: POLL_MS,
  });
  const locale = i18n.language;
  return (
    <>
      <PageHeader title={t("nav.instanceJobs")} />
      {jobs.isPending && <Spinner label={t("common.loading")} />}
      {jobs.isError && <Alert>{errorMessage(jobs.error, t)}</Alert>}
      {jobs.data && (
        <div className="space-y-6">
          <Card title={t("system.queue")}>
            {jobs.data.counts.length === 0 ? (
              <p className="text-sm text-neutral-600 dark:text-neutral-300">{t("jobs.none")}</p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-sm">
                  <thead className="text-xs uppercase text-neutral-500">
                    <tr>
                      <th scope="col" className="py-2 pr-4">
                        {t("jobs.kind")}
                      </th>
                      <th scope="col" className="py-2 pr-4">
                        {t("jobs.state")}
                      </th>
                      <th scope="col" className="py-2 pr-4 text-right">
                        {t("system.count")}
                      </th>
                      <th scope="col" className="py-2">
                        {t("system.oldestDue")}
                      </th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-neutral-200 dark:divide-neutral-800">
                    {jobs.data.counts.map((row) => (
                      <tr key={`${row.kind}-${row.state}`}>
                        <td className="py-2 pr-4">
                          {t(`jobs.kinds.${row.kind}`, { defaultValue: row.kind })}
                        </td>
                        <td className="py-2 pr-4">{t(`jobs.states.${row.state}`)}</td>
                        <td className="py-2 pr-4 text-right tabular-nums">{row.count}</td>
                        <td className="py-2">
                          {row.oldest_due ? formatDateTime(row.oldest_due, locale) : "—"}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>
          <Card title={t("system.failed")}>
            {jobs.data.failed.length === 0 ? (
              <p className="text-sm text-neutral-600 dark:text-neutral-300">
                {t("system.noFailures")}
              </p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-sm">
                  <thead className="text-xs uppercase text-neutral-500">
                    <tr>
                      <th scope="col" className="py-2 pr-4">
                        {t("jobs.kind")}
                      </th>
                      <th scope="col" className="py-2 pr-4">
                        {t("system.error")}
                      </th>
                      <th scope="col" className="py-2 pr-4 text-right">
                        {t("system.attempt")}
                      </th>
                      <th scope="col" className="py-2 pr-4">
                        {t("system.finished")}
                      </th>
                      <th scope="col" className="py-2">
                        {t("system.organization")}
                      </th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-neutral-200 dark:divide-neutral-800">
                    {jobs.data.failed.map((job) => (
                      <tr key={job.id}>
                        <td className="py-2 pr-4">
                          {t(`jobs.kinds.${job.kind}`, { defaultValue: job.kind })}
                        </td>
                        <td className="py-2 pr-4">
                          {job.error_code
                            ? t(`errors.${job.error_code}`, { defaultValue: job.error_code })
                            : "—"}
                        </td>
                        <td className="py-2 pr-4 text-right tabular-nums">{job.attempt}</td>
                        <td className="py-2 pr-4">
                          {job.finished_at ? formatDateTime(job.finished_at, locale) : "—"}
                        </td>
                        <td className="py-2 font-mono text-xs">{job.organization_id ?? "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>
        </div>
      )}
    </>
  );
}
