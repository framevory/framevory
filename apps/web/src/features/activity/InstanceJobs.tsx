import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";

import { RowNote } from "../../components/Rows";
import { Table } from "../../components/Table";
import { Alert, Card, Spinner } from "../../components/ui";
import { api, unwrap } from "../../lib/api/client";
import { errorMessage } from "../../lib/errors";
import { formatDateTime } from "../../lib/format";
import { JobState } from "./JobState";

const POLL_MS = 15_000;

/** Job counts of the whole instance and recent failures, without job content. */
export function InstanceJobs() {
  const { t, i18n } = useTranslation();
  const jobs = useQuery({
    queryKey: ["admin-jobs"],
    queryFn: ({ signal }) => unwrap(api.GET("/api/v1/admin/jobs", { signal })),
    refetchInterval: POLL_MS,
  });
  const locale = i18n.language;
  return (
    <>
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
