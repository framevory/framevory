import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { Row, Rows } from "../../components/Rows";
import { State } from "../../components/State";
import { Alert, Button, Card, PageHeader, Spinner } from "../../components/ui";
import { api, unwrap, type Schemas } from "../../lib/api/client";
import { errorMessage } from "../../lib/errors";
import { formatBytes } from "../../lib/format";
import {
  Detail,
  EndpointName,
  EndpointSummary,
  type Settings,
  Source,
  type Task,
  TASKS,
} from "./aiShared";
import { ConnectionsCard } from "./ConnectionsCard";
import { HealthResults } from "./HealthResults";
import { PolicyDialog } from "./PolicyDialog";
import { SearchMethodCard } from "./SearchMethodCard";
import { TaskDialog } from "./TaskDialog";

type InstanceTask = Schemas["InstanceTaskOut"];

/** AI providers of the instance, the tasks, the search method and the policy; instance admins. */
export function ProvidersPage() {
  const { t } = useTranslation();
  const settings = useQuery({
    queryKey: ["admin-providers"],
    queryFn: () => unwrap(api.GET("/api/v1/admin/providers")),
  });
  if (settings.isPending) return <Spinner label={t("common.loading")} />;
  if (settings.isError) return <Alert>{errorMessage(settings.error, t)}</Alert>;
  const data = settings.data;
  return (
    <>
      <PageHeader title={t("ai.instanceTitle")} intro={t("ai.instanceIntro")} />
      <div className="space-y-8">
        {!data.editable && <Alert tone="info">{t("ai.locked")}</Alert>}
        <ConnectionsCard settings={data} />
        <Card title={t("ai.tasksTitle")} hint={t("ai.tasksHint")} flush>
          <Rows label={t("ai.tasksTitle")}>
            {TASKS.map((task) => (
              <TaskRow key={task} settings={data} task={task} />
            ))}
          </Rows>
        </Card>
        <SearchMethodCard settings={data} />
        <PolicyCard settings={data} />
      </div>
    </>
  );
}

/** What serves one task, with a test and a dialog to change it. */
function TaskRow({ settings, task }: { settings: Settings; task: Task }) {
  const { t } = useTranslation();
  const [editing, setEditing] = useState(false);
  const name = t(`ai.tasks.${task}`);
  const current = settings.tasks.find((item) => item.task === task);
  const test = useMutation({
    mutationFn: () =>
      unwrap(api.POST("/api/v1/admin/providers/{task}/test", { params: { path: { task } } })),
  });
  return (
    <Row
      title={<h3>{name}</h3>}
      detail={t(`ai.taskHints.${task}`)}
      below={
        <>
          {current && <TaskDetails task={current} />}
          {test.error && (
            <div className="mt-3">
              <Alert>{errorMessage(test.error, t)}</Alert>
            </div>
          )}
          {test.data && <HealthResults results={test.data} />}
          {editing && (
            <TaskDialog
              settings={settings}
              task={task}
              onClose={() => {
                setEditing(false);
              }}
            />
          )}
        </>
      }
    >
      {current ? (
        <EndpointName endpoint={current.endpoint} />
      ) : (
        <State tone="off">{t("ai.notConfiguredTask")}</State>
      )}
      <div className="flex justify-end gap-1 sm:w-36">
        {current && (
          <Button
            variant="ghost"
            busy={test.isPending}
            aria-label={t("ai.testTask", { task: name })}
            onClick={() => {
              test.mutate();
            }}
          >
            {t("ai.test")}
          </Button>
        )}
        {settings.editable && task !== "embedding" && (
          <Button
            variant="secondary"
            aria-label={t(current ? "ai.changeTask" : "ai.setUpTask", { task: name })}
            onClick={() => {
              test.reset();
              setEditing(true);
            }}
          >
            {t(current ? "ai.change" : "ai.setUp")}
          </Button>
        )}
      </div>
    </Row>
  );
}

/** Endpoints, limits and prices of a task, shown on request. */
function TaskDetails({ task }: { task: InstanceTask }) {
  const { t, i18n } = useTranslation();
  const limits = task.limits;
  return (
    <details className="mt-1">
      <summary className="w-fit rounded-md text-xs text-muted hover:text-ink">
        {t("ai.details")}
      </summary>
      <dl className="mt-2 space-y-1.5 text-sm">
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
        <Source origin={task.origin} />
      </dl>
    </details>
  );
}

/** Mode and organization policy of the instance. */
function PolicyCard({ settings }: { settings: Settings }) {
  const { t } = useTranslation();
  const [editing, setEditing] = useState(false);
  return (
    <Card
      title={t("ai.policy")}
      hint={t("ai.policyHint")}
      actions={
        settings.editable && (
          <Button
            variant="secondary"
            aria-label={t("ai.editPolicy")}
            onClick={() => {
              setEditing(true);
            }}
          >
            {t("common.edit")}
          </Button>
        )
      }
    >
      <dl className="space-y-2 text-sm">
        <Detail term={t("ai.mode")}>{t(`ai.modes.${settings.mode}`)}</Detail>
        <Detail term={t("ai.orgOverrides")}>
          {settings.allow_org_overrides
            ? settings.org_providers.map((provider) => t(`ai.providers.${provider}`)).join(", ") ||
              t("ai.noProviders")
            : t("ai.overridesOff")}
        </Detail>
        {settings.org_endpoints.length > 0 && (
          <Detail term={t("ai.approvedEndpoints")}>{settings.org_endpoints.join(", ")}</Detail>
        )}
        <Source origin={settings.policy_origin} />
      </dl>
      {editing && (
        <PolicyDialog
          settings={settings}
          onClose={() => {
            setEditing(false);
          }}
        />
      )}
    </Card>
  );
}
