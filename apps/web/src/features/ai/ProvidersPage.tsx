import { useMutation, useQuery } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";

import { Alert, Button, Card, PageHeader, Spinner } from "../../components/ui";
import { api, unwrap, type Schemas } from "../../lib/api/client";
import { errorMessage } from "../../lib/errors";
import { formatBytes } from "../../lib/format";
import { HealthResults } from "./HealthResults";

type InstanceTask = Schemas["InstanceTaskOut"];
type Endpoint = Schemas["EndpointOut"];

export const TASKS = ["vision", "embedding", "assistant", "transcription"] as const;

/** One term and its description. */
export function Detail({ term, children }: { term: string; children: ReactNode }) {
  return (
    <div className="flex flex-wrap gap-x-2">
      <dt className="text-neutral-500">{term}</dt>
      <dd className="font-medium">{children}</dd>
    </div>
  );
}

/** Provider, model, address and key state of an endpoint. */
export function EndpointSummary({ endpoint }: { endpoint: Endpoint }) {
  const { t } = useTranslation();
  return (
    <>
      {t(`ai.providers.${endpoint.provider}`)} · {endpoint.model}
      {endpoint.base_url && ` · ${endpoint.base_url}`}
      {endpoint.has_key && ` · ${t("ai.keySet")}`}
    </>
  );
}

/** Instance AI defaults and the organization policy, with provider tests; instance admins. */
export function ProvidersPage() {
  const { t } = useTranslation();
  const settings = useQuery({
    queryKey: ["admin-providers"],
    queryFn: () => unwrap(api.GET("/api/v1/admin/providers")),
  });
  if (settings.isPending) return <Spinner label={t("common.loading")} />;
  if (settings.isError) return <Alert>{errorMessage(settings.error, t)}</Alert>;
  const data = settings.data;
  const configured = new Set(data.tasks.map((task) => task.task));
  const missing = TASKS.filter((task) => !configured.has(task));
  return (
    <>
      <PageHeader title={t("ai.instanceTitle")} />
      <div className="space-y-6">
        <Card title={t("ai.policy")}>
          <dl className="space-y-2 text-sm">
            <Detail term={t("ai.mode")}>{t(`ai.modes.${data.mode}`)}</Detail>
            <Detail term={t("ai.orgOverrides")}>
              {data.allow_org_overrides
                ? data.org_providers.map((provider) => t(`ai.providers.${provider}`)).join(", ") ||
                  t("ai.noProviders")
                : t("ai.overridesOff")}
            </Detail>
            {data.org_endpoints.length > 0 && (
              <Detail term={t("ai.approvedEndpoints")}>{data.org_endpoints.join(", ")}</Detail>
            )}
          </dl>
          <p className="mt-4 text-sm text-neutral-500">{t("ai.configHint")}</p>
        </Card>
        {data.tasks.map((task) => (
          <InstanceTaskCard key={task.task} task={task} />
        ))}
        {missing.length > 0 && (
          <Card title={t("ai.notConfigured")}>
            <p className="text-sm text-neutral-600 dark:text-neutral-300">
              {missing.map((task) => t(`ai.tasks.${task}`)).join(", ")}
            </p>
          </Card>
        )}
      </div>
    </>
  );
}

/** Settings of one task and a button that tests its endpoints. */
function InstanceTaskCard({ task }: { task: InstanceTask }) {
  const { t, i18n } = useTranslation();
  const test = useMutation({
    mutationFn: () =>
      unwrap(
        api.POST("/api/v1/admin/providers/{task}/test", {
          params: { path: { task: task.task } },
        }),
      ),
  });
  const limits = task.limits;
  return (
    <Card
      title={t(`ai.tasks.${task.task}`)}
      actions={
        <Button
          variant="secondary"
          busy={test.isPending}
          onClick={() => {
            test.mutate();
          }}
        >
          {t("ai.test")}
        </Button>
      }
    >
      <dl className="space-y-2 text-sm">
        <Detail term={t("ai.primaryEndpoint")}>
          <EndpointSummary endpoint={task.endpoint} />
        </Detail>
        <Detail term={t("ai.fallbackEndpoint")}>
          {task.fallback ? <EndpointSummary endpoint={task.fallback} /> : t("ai.none")}
        </Detail>
        {task.profile && (
          <Detail term={t("ai.profile")}>
            {t("ai.profileValue", { profile: task.profile, dimensions: task.dimensions })}
          </Detail>
        )}
        <Detail term={t("ai.limits")}>
          {t("ai.limitsValue", {
            timeout: limits.timeout_seconds,
            retries: limits.max_retries,
            input: formatBytes(limits.max_input_bytes, i18n.language),
            output: limits.max_output_tokens,
          })}
          {limits.requests_per_minute !== null &&
            ` · ${t("ai.rate", { count: limits.requests_per_minute })}`}
        </Detail>
        <Detail term={t("ai.pricing")}>
          {task.pricing
            ? t("ai.pricingValue", {
                input: task.pricing.input_per_million_tokens,
                output: task.pricing.output_per_million_tokens,
                currency: task.pricing.currency,
              })
            : t("ai.none")}
        </Detail>
      </dl>
      {test.error && <Alert>{errorMessage(test.error, t)}</Alert>}
      {test.data && <HealthResults results={test.data} />}
    </Card>
  );
}
