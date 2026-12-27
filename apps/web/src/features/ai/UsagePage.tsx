import { useQuery } from "@tanstack/react-query";
import { useParams } from "@tanstack/react-router";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { RowNote } from "../../components/Rows";
import { Table } from "../../components/Table";
import { Alert, Card, PageHeader, Select, Spinner } from "../../components/ui";
import { api, unwrap } from "../../lib/api/client";
import { errorMessage } from "../../lib/errors";
import { useOrganization } from "../../lib/session";
import { QuotaMeters } from "../quotas/QuotaMeters";

const PERIODS = [7, 30, 90] as const;
const MS_PER_MINUTE = 60_000;
const CELL = "text-right tabular-nums";

/** AI requests, tokens and estimated costs of the organization; admins only. */
export function UsagePage() {
  const { t, i18n } = useTranslation();
  const { orgSlug } = useParams({ from: "/org-admin/$orgSlug/usage" });
  const { organization, isPending } = useOrganization(orgSlug);
  const [days, setDays] = useState<number>(30);
  const orgId = organization?.id ?? "";
  const usage = useQuery({
    queryKey: ["org-usage", orgId, days],
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/orgs/{org_id}/ai-usage", {
          params: { path: { org_id: orgId }, query: { days } },
        }),
      ),
    enabled: organization?.role === "admin",
  });
  const limits = useQuery({
    queryKey: ["org-quotas", orgId],
    queryFn: () =>
      unwrap(api.GET("/api/v1/orgs/{org_id}/usage", { params: { path: { org_id: orgId } } })),
    enabled: organization?.role === "admin",
  });
  if (isPending) return <Spinner label={t("common.loading")} />;
  if (!organization) return <Alert>{t("errors.not_found")}</Alert>;
  if (organization.role !== "admin") return <Alert>{t("errors.forbidden")}</Alert>;
  const number = new Intl.NumberFormat(i18n.language);
  const cost = (value: string | null, currency: string | null) =>
    value === null || currency === null
      ? t("usage.noPrice")
      : new Intl.NumberFormat(i18n.language, {
          style: "currency",
          currency,
          maximumFractionDigits: 4,
        }).format(Number(value));
  return (
    <>
      <PageHeader
        title={t("nav.usage")}
        actions={
          <div className="flex items-center gap-2">
            <label htmlFor="usage-period" className="text-sm text-muted">
              {t("usage.period")}
            </label>
            <Select
              id="usage-period"
              value={days}
              onChange={(event) => {
                setDays(Number(event.target.value));
              }}
            >
              {PERIODS.map((period) => (
                <option key={period} value={period}>
                  {t("usage.days", { count: period })}
                </option>
              ))}
            </Select>
          </div>
        }
      />
      <div className="mb-8">
        <Card title={t("quotas.title")} hint={t("quotas.periodHint")}>
          {limits.isPending && <Spinner label={t("common.loading")} />}
          {limits.isError && <Alert>{errorMessage(limits.error, t)}</Alert>}
          {limits.data && <QuotaMeters status={limits.data} />}
        </Card>
      </div>
      {usage.isPending && <Spinner label={t("common.loading")} />}
      {usage.isError && <Alert>{errorMessage(usage.error, t)}</Alert>}
      {usage.data && (
        <div className="space-y-8">
          <Card title={t("usage.totals")} hint={t("usage.costHint")} flush>
            {usage.data.totals.length === 0 ? (
              <RowNote>{t("usage.empty")}</RowNote>
            ) : (
              <Table
                caption={t("usage.totals")}
                columns={[
                  { key: "task", label: t("usage.task") },
                  { key: "provider", label: t("usage.provider") },
                  { key: "requests", label: t("usage.requests"), numeric: true },
                  { key: "failures", label: t("usage.failures"), numeric: true },
                  { key: "input", label: t("usage.inputTokens"), numeric: true },
                  { key: "output", label: t("usage.outputTokens"), numeric: true },
                  { key: "audio", label: t("usage.audioMinutes"), numeric: true },
                  { key: "cost", label: t("usage.cost"), numeric: true },
                ]}
              >
                {usage.data.totals.map((row) => (
                  <tr key={`${row.task}-${row.provider}-${row.model}-${row.configured_by}`}>
                    <td className="text-ink">{t(`ai.tasks.${row.task}`)}</td>
                    <td className="text-ink">
                      {t(`ai.providers.${row.provider}`)} · {row.model}
                      <span className="block text-muted">
                        {t(
                          row.configured_by === "organization"
                            ? "ai.organizationProvider"
                            : "ai.instanceDefault",
                        )}
                      </span>
                    </td>
                    <td className={CELL}>{number.format(row.requests)}</td>
                    <td className={CELL}>{number.format(row.failures)}</td>
                    <td className={CELL}>{number.format(row.input_tokens)}</td>
                    <td className={CELL}>{number.format(row.output_tokens)}</td>
                    <td className={CELL}>
                      {number.format(Math.round(row.audio_ms / MS_PER_MINUTE))}
                    </td>
                    <td className={CELL}>{cost(row.estimated_cost, row.currency)}</td>
                  </tr>
                ))}
              </Table>
            )}
          </Card>
          {usage.data.daily.length > 0 && (
            <Card title={t("usage.daily")} flush>
              <Table
                caption={t("usage.daily")}
                columns={[
                  { key: "day", label: t("usage.day") },
                  { key: "requests", label: t("usage.requests"), numeric: true },
                  { key: "failures", label: t("usage.failures"), numeric: true },
                  { key: "input", label: t("usage.inputTokens"), numeric: true },
                  { key: "output", label: t("usage.outputTokens"), numeric: true },
                ]}
              >
                {usage.data.daily.map((row) => (
                  <tr key={row.day}>
                    <td className="text-ink">
                      {new Intl.DateTimeFormat(i18n.language, {
                        dateStyle: "medium",
                        timeZone: "UTC",
                      }).format(new Date(row.day))}
                    </td>
                    <td className={CELL}>{number.format(row.requests)}</td>
                    <td className={CELL}>{number.format(row.failures)}</td>
                    <td className={CELL}>{number.format(row.input_tokens)}</td>
                    <td className={CELL}>{number.format(row.output_tokens)}</td>
                  </tr>
                ))}
              </Table>
            </Card>
          )}
        </div>
      )}
    </>
  );
}
