import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useParams } from "@tanstack/react-router";
import { useState } from "react";
import { Controller, useForm } from "react-hook-form";
import { useTranslation } from "react-i18next";
import { z } from "zod";

import { Dialog } from "../../components/Dialog";
import { Row, Rows } from "../../components/Rows";
import {
  Alert,
  Button,
  Card,
  Field,
  Input,
  PageHeader,
  Select,
  Spinner,
} from "../../components/ui";
import { api, unwrap, type Schemas } from "../../lib/api/client";
import { errorMessage } from "../../lib/errors";
import { useOrganization } from "../../lib/session";
import { EndpointSummary } from "./aiShared";
import { HealthResults } from "./HealthResults";
import { ModelField } from "./ModelField";

type OrgTask = Schemas["OrgTaskOut"];
type Provider = Schemas["ProviderName"];

const overrideSchema = z.object({
  provider: z.string().min(1),
  model: z.string().trim().min(1).max(200),
  base_url: z.string(),
  api_key: z.string().max(4096),
});
type OverrideValues = z.infer<typeof overrideSchema>;

/** Which providers serve the organization, with organization overrides; admins only. */
export function OrgAiPage() {
  const { t } = useTranslation();
  const { orgSlug } = useParams({ from: "/org-admin/$orgSlug/ai" });
  const { organization, isPending } = useOrganization(orgSlug);
  const orgId = organization?.id ?? "";
  const settings = useQuery({
    queryKey: ["org-ai", orgId],
    queryFn: () =>
      unwrap(api.GET("/api/v1/orgs/{org_id}/ai", { params: { path: { org_id: orgId } } })),
    enabled: organization?.role === "admin",
  });
  if (isPending) return <Spinner label={t("common.loading")} />;
  if (!organization) return <Alert>{t("errors.not_found")}</Alert>;
  if (organization.role !== "admin") return <Alert>{t("errors.forbidden")}</Alert>;
  return (
    <>
      <PageHeader
        title={t("nav.ai")}
        intro={settings.data && t("ai.orgIntro", { mode: t(`ai.modes.${settings.data.mode}`) })}
        actions={
          <Link to="/org-admin/$orgSlug/usage" params={{ orgSlug }} className="link text-sm">
            {t("ai.viewUsage")}
          </Link>
        }
      />
      {settings.isPending && <Spinner label={t("common.loading")} />}
      {settings.isError && <Alert>{errorMessage(settings.error, t)}</Alert>}
      {settings.data && (
        <Card title={t("ai.tasksTitle")} flush>
          <Rows label={t("ai.tasksTitle")}>
            {settings.data.tasks.map((task) => (
              <OrgTaskRow
                key={task.task}
                orgId={orgId}
                task={task}
                endpoints={settings.data.endpoints}
              />
            ))}
          </Rows>
        </Card>
      )}
    </>
  );
}

/** One task: what serves it, a test and a dialog for a provider of the organization. */
function OrgTaskRow({
  orgId,
  task,
  endpoints,
}: {
  orgId: string;
  task: OrgTask;
  endpoints: string[];
}) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const path = { params: { path: { org_id: orgId, task: task.task } } };
  const refresh = () => queryClient.invalidateQueries({ queryKey: ["org-ai", orgId] });
  const test = useMutation({
    mutationFn: () => unwrap(api.POST("/api/v1/orgs/{org_id}/ai/{task}/test", path)),
  });
  const remove = useMutation({
    mutationFn: () => unwrap(api.DELETE("/api/v1/orgs/{org_id}/ai/{task}", path)),
    onSuccess: () => {
      test.reset();
    },
    onSettled: refresh,
  });
  const serving = task.override ?? task.instance;
  const [editing, setEditing] = useState(false);
  const name = t(`ai.tasks.${task.task}`);
  const close = () => {
    setEditing(false);
  };
  return (
    <Row
      title={<h3>{name}</h3>}
      detail={
        serving ? (
          <>
            {t(task.override ? "ai.organizationProvider" : "ai.instanceDefault")}:{" "}
            <EndpointSummary endpoint={serving} />
          </>
        ) : (
          t("ai.notConfiguredTask")
        )
      }
      below={
        <div className="space-y-3 text-muted not-empty:mt-1">
          {!task.override_allowed && (
            <p>{t(task.task === "embedding" ? "ai.embeddingFixed" : "ai.overrideUnavailable")}</p>
          )}
          {task.override_blocked && <Alert tone="warning">{t("ai.blocked")}</Alert>}
          {(test.error ?? remove.error) && (
            <Alert>{errorMessage(test.error ?? remove.error, t)}</Alert>
          )}
          {test.data && <HealthResults results={test.data} />}
          {editing && (
            <Dialog title={t("ai.overrideFor", { task: name })} onClose={close}>
              <OverrideForm
                orgId={orgId}
                task={task}
                endpoints={endpoints}
                onSaved={() => {
                  test.reset();
                  close();
                }}
              />
            </Dialog>
          )}
        </div>
      }
    >
      {serving && (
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
      {task.override && (
        <Button
          variant="secondary"
          busy={remove.isPending}
          onClick={() => {
            remove.mutate();
          }}
        >
          {t("ai.useInstanceDefault")}
        </Button>
      )}
      {task.override_allowed && (
        <Button
          variant="secondary"
          aria-label={t(task.override ? "ai.changeTask" : "ai.useOwnProviderFor", { task: name })}
          onClick={() => {
            setEditing(true);
          }}
        >
          {t(task.override ? "ai.change" : "ai.useOwnProvider")}
        </Button>
      )}
    </Row>
  );
}

/** Form that sets the organization's own provider for a task. */
function OverrideForm({
  orgId,
  task,
  endpoints,
  onSaved,
}: {
  orgId: string;
  task: OrgTask;
  endpoints: string[];
  onSaved: () => void;
}) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const current = task.override;
  const form = useForm<OverrideValues>({
    resolver: zodResolver(overrideSchema),
    defaultValues: {
      provider: current?.provider ?? task.providers[0] ?? "",
      model: current?.model ?? "",
      base_url: current?.base_url ?? "",
      api_key: "",
    },
  });
  const models = useMutation({
    mutationFn: (values: OverrideValues) =>
      unwrap(
        api.POST("/api/v1/orgs/{org_id}/ai/{task}/models", {
          params: { path: { org_id: orgId, task: task.task } },
          body: {
            provider: values.provider as Provider,
            base_url: values.base_url || null,
            api_key: values.api_key || null,
          },
        }),
      ),
  });
  const save = useMutation({
    mutationFn: (values: OverrideValues) =>
      unwrap(
        api.PUT("/api/v1/orgs/{org_id}/ai/{task}", {
          params: { path: { org_id: orgId, task: task.task } },
          body: {
            provider: values.provider as Provider,
            model: values.model,
            base_url: values.base_url || null,
            api_key: values.api_key || null,
          },
        }),
      ),
    onSuccess: (data) => {
      form.resetField("api_key");
      onSaved();
      queryClient.setQueryData(["org-ai", orgId], data);
    },
  });
  return (
    <form
      noValidate
      className="grid gap-4 sm:grid-cols-2"
      aria-label={t("ai.overrideFor", { task: t(`ai.tasks.${task.task}`) })}
      onSubmit={(event) =>
        void form.handleSubmit((values) => {
          save.mutate(values);
        })(event)
      }
    >
      {save.error && (
        <div className="sm:col-span-2">
          <Alert>{errorMessage(save.error, t)}</Alert>
        </div>
      )}
      <Field label={t("ai.provider")}>
        {(id) => (
          <Select id={id} {...form.register("provider", { onChange: models.reset })}>
            {task.providers.map((provider) => (
              <option key={provider} value={provider}>
                {t(`ai.providers.${provider}`)}
              </option>
            ))}
          </Select>
        )}
      </Field>
      <Field label={t("ai.endpoint")} hint={t("ai.endpointHint")}>
        {(id, describedBy) => (
          <Select id={id} aria-describedby={describedBy} {...form.register("base_url")}>
            <option value="">{t("ai.publicEndpoint")}</option>
            {endpoints.map((endpoint) => (
              <option key={endpoint} value={endpoint}>
                {endpoint}
              </option>
            ))}
          </Select>
        )}
      </Field>
      <Field label={t("ai.apiKey")} hint={t(current?.has_key ? "ai.apiKeyKeep" : "ai.apiKeyHint")}>
        {(id, describedBy) => (
          <Input
            id={id}
            type="password"
            autoComplete="off"
            aria-describedby={describedBy}
            {...form.register("api_key")}
          />
        )}
      </Field>
      <div className="space-y-2 sm:col-span-2">
        <Controller
          control={form.control}
          name="model"
          render={({ field, fieldState }) => (
            <ModelField
              label={t("ai.model")}
              value={field.value}
              onChange={field.onChange}
              models={models.data?.models}
              loading={models.isPending}
              failure={models.error ? errorMessage(models.error, t) : undefined}
              error={fieldState.error && t("validation.required")}
            />
          )}
        />
        <Button
          variant="secondary"
          busy={models.isPending}
          onClick={() => {
            models.mutate(form.getValues());
          }}
        >
          {t("ai.loadModels")}
        </Button>
      </div>
      <div className="sm:col-span-2">
        <Button type="submit" busy={save.isPending}>
          {t("ai.save")}
        </Button>
      </div>
    </form>
  );
}
