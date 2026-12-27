import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { Link } from "@tanstack/react-router";

import { Row, RowNote, Rows } from "../../components/Rows";
import { State, type StateTone } from "../../components/State";
import { Table } from "../../components/Table";
import { Alert, Button, Card, PageHeader, Spinner } from "../../components/ui";
import { api, type Schemas, unwrap } from "../../lib/api/client";
import { errorMessage } from "../../lib/errors";
import { formatDateTime } from "../../lib/format";
import { JobState } from "../org/JobState";

const POLL_MS = 15_000;

const ROUTE_TONES: Record<Schemas["AiRouteOut"]["status"], StateTone> = {
  ready: "ok",
  blocked: "warning",
  not_configured: "off",
};

/** Instance AI defaults per task, read from the configuration without a provider call. */
function AiRoutes({ routes }: { routes: Schemas["AiRouteOut"][] }) {
  const { t } = useTranslation();
  return (
    <Card
      title={t("system.aiTitle")}
      hint={t("system.aiHint")}
      actions={
        <Link to="/admin/providers" className="link text-sm">
          {t("system.aiTest")}
        </Link>
      }
      flush
    >
      <Rows label={t("system.aiTitle")}>
        {routes.map((route) => (
          <Row
            key={route.task}
            title={t(`ai.tasks.${route.task}`)}
            detail={
              route.provider && (
                <>
                  {t(`ai.providers.${route.provider}`)} · {route.model}
                  {route.has_fallback && ` · ${t("system.withFallback")}`}
                </>
              )
            }
          >
            <State tone={ROUTE_TONES[route.status]}>{t(`system.aiStatuses.${route.status}`)}</State>
          </Row>
        ))}
      </Rows>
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
        intro={health.data && t("system.version", { version: health.data.version })}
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
        <div className="space-y-8">
          <Card title={t("system.services")} flush>
            <Rows label={t("system.services")}>
              {health.data.checks.map((check) => (
                <Row
                  key={check.name}
                  title={t(`system.checks.${check.name}`)}
                  detail={
                    check.error_code &&
                    t(`system.errors.${check.error_code}`, {
                      defaultValue: t(`errors.${check.error_code}`, {
                        defaultValue: check.error_code,
                      }),
                    })
                  }
                >
                  <span className="text-muted tabular-nums">
                    {t("system.latency", { ms: Math.round(check.latency_ms) })}
                  </span>
                  <State tone={check.status === "ok" ? "ok" : "danger"}>
                    {t(`system.statuses.${check.status}`)}
                  </State>
                </Row>
              ))}
            </Rows>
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
        <div className="space-y-8">
          <Card title={t("system.queue")} flush>
            {jobs.data.counts.length === 0 ? (
              <RowNote>{t("jobs.none")}</RowNote>
            ) : (
              <Table
                caption={t("system.queue")}
                columns={[
                  { key: "kind", label: t("jobs.kind") },
                  { key: "state", label: t("jobs.state") },
                  { key: "count", label: t("system.count"), numeric: true },
                  { key: "due", label: t("system.oldestDue") },
                ]}
              >
                {jobs.data.counts.map((row) => (
                  <tr key={`${row.kind}-${row.state}`}>
                    <td className="text-ink">
                      {t(`jobs.kinds.${row.kind}`, { defaultValue: row.kind })}
                    </td>
                    <td>
                      <JobState job={{ state: row.state, error_code: null }} />
                    </td>
                    <td className="text-right tabular-nums">{row.count}</td>
                    <td>{row.oldest_due ? formatDateTime(row.oldest_due, locale) : "—"}</td>
                  </tr>
                ))}
              </Table>
            )}
          </Card>
          <Card title={t("system.failed")} flush>
            {jobs.data.failed.length === 0 ? (
              <RowNote>{t("system.noFailures")}</RowNote>
            ) : (
              <Table
                caption={t("system.failed")}
                columns={[
                  { key: "kind", label: t("jobs.kind") },
                  { key: "error", label: t("system.error") },
                  { key: "attempt", label: t("system.attempt"), numeric: true },
                  { key: "finished", label: t("system.finished") },
                  { key: "organization", label: t("system.organization") },
                ]}
              >
                {jobs.data.failed.map((job) => (
                  <tr key={job.id}>
                    <td className="text-ink">
                      {t(`jobs.kinds.${job.kind}`, { defaultValue: job.kind })}
                    </td>
                    <td>
                      {job.error_code
                        ? t(`errors.${job.error_code}`, { defaultValue: job.error_code })
                        : "—"}
                    </td>
                    <td className="text-right tabular-nums">{job.attempt}</td>
                    <td>{job.finished_at ? formatDateTime(job.finished_at, locale) : "—"}</td>
                    <td className="font-mono text-xs">{job.organization_id ?? "—"}</td>
                  </tr>
                ))}
              </Table>
            )}
          </Card>
        </div>
      )}
    </>
  );
}
