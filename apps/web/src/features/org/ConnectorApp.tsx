import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useForm } from "react-hook-form";
import { useTranslation } from "react-i18next";
import { z } from "zod";

import { Dialog } from "../../components/Dialog";
import { Alert, Button, CopyField, Field, Input, Spinner } from "../../components/ui";
import { api, type Schemas, unwrap } from "../../lib/api/client";
import { errorMessage } from "../../lib/errors";

type App = Schemas["ConnectorAppOut"];
type CloudProvider = "google_drive" | "microsoft";

const DEFAULT_TENANT = "organizations";
const TENANT = /^[A-Za-z0-9][A-Za-z0-9.-]{0,99}$/;

const appSchema = z.object({
  client_id: z.string().trim().min(1).max(255),
  client_secret: z.string().trim().max(4096),
  tenant: z.string().trim().regex(TENANT),
});

type AppValues = z.infer<typeof appSchema>;

/** Dialog that changes or removes the app of a cloud service; instance admins only. */
export function ConnectorAppDialog({
  provider,
  onClose,
}: {
  provider: CloudProvider;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const service = t(`sources.kinds.${provider}`);
  return (
    <Dialog title={t("sources.app.title", { service })} onClose={onClose}>
      <ConnectorAppSettings provider={provider} onDone={onClose} />
    </Dialog>
  );
}

/** Redirect address and credentials of the app of one cloud service. */
export function ConnectorAppSettings({
  provider,
  onDone,
}: {
  provider: CloudProvider;
  onDone?: () => void;
}) {
  const { t } = useTranslation();
  const apps = useQuery({
    queryKey: ["connector-apps"],
    queryFn: () => unwrap(api.GET("/api/v1/admin/connectors")),
  });
  if (apps.isPending) return <Spinner label={t("common.loading")} />;
  if (apps.isError) return <Alert>{errorMessage(apps.error, t)}</Alert>;
  const app = apps.data.apps.find((item) => item.provider === provider);
  return (
    <div className="space-y-4">
      <p className="text-sm text-neutral-600 dark:text-neutral-300">
        {t(`sources.app.steps.${provider}`)}
      </p>
      <CopyField
        label={t("sources.app.redirect")}
        value={apps.data.redirect_uri}
        copyLabel={t("common.copy")}
        copiedLabel={t("common.copied")}
      />
      {app?.origin === "config" && (
        <p className="text-sm text-neutral-600 dark:text-neutral-300">
          {t("sources.app.fromConfig")}
        </p>
      )}
      <AppForm provider={provider} app={app} onDone={onDone} />
    </div>
  );
}

/** Client ID, write-only secret and tenant of an app. */
function AppForm({
  provider,
  app,
  onDone,
}: {
  provider: CloudProvider;
  app?: App;
  onDone?: () => void;
}) {
  const { t } = useTranslation();
  const client = useQueryClient();
  const path = { params: { path: { provider } } };
  const stored = app?.origin === "database";
  const form = useForm<AppValues>({
    resolver: zodResolver(appSchema),
    defaultValues: {
      client_id: app?.client_id ?? "",
      client_secret: "",
      tenant: app?.tenant ?? DEFAULT_TENANT,
    },
  });
  const refresh = () =>
    Promise.all([
      client.invalidateQueries({ queryKey: ["connector-apps"] }),
      client.invalidateQueries({ queryKey: ["connectors"] }),
    ]);
  const save = useMutation({
    mutationFn: (values: AppValues) =>
      unwrap(
        api.PUT("/api/v1/admin/connectors/{provider}", {
          ...path,
          body: {
            client_id: values.client_id,
            client_secret: values.client_secret || null,
            tenant: provider === "microsoft" ? values.tenant : null,
          },
        }),
      ),
    onSuccess: async () => {
      await refresh();
      onDone?.();
    },
  });
  const remove = useMutation({
    mutationFn: () => unwrap(api.DELETE("/api/v1/admin/connectors/{provider}", path)),
    onSuccess: async () => {
      await refresh();
      onDone?.();
    },
  });
  const errors = form.formState.errors;
  const error = save.error ?? remove.error;
  return (
    <form
      noValidate
      className="space-y-4"
      onSubmit={(event) =>
        void form.handleSubmit((values) => {
          save.mutate(values);
        })(event)
      }
    >
      {error && <Alert>{errorMessage(error, t)}</Alert>}
      <Field
        label={t("sources.app.clientId")}
        hint={stored ? t("sources.app.clientIdHint") : undefined}
        error={errors.client_id && t("validation.required")}
      >
        {(id, describedBy) => (
          <Input
            id={id}
            autoComplete="off"
            aria-describedby={describedBy}
            {...form.register("client_id")}
          />
        )}
      </Field>
      <Field
        label={t("sources.app.clientSecret")}
        hint={stored ? t("sources.app.secretKept") : t("sources.app.secretHint")}
      >
        {(id, describedBy) => (
          <Input
            id={id}
            type="password"
            autoComplete="off"
            aria-describedby={describedBy}
            {...form.register("client_secret")}
          />
        )}
      </Field>
      {provider === "microsoft" && (
        <Field
          label={t("sources.app.tenant")}
          hint={t("sources.app.tenantHint")}
          error={errors.tenant && t("sources.app.tenantInvalid")}
        >
          {(id, describedBy) => (
            <Input
              id={id}
              autoComplete="off"
              aria-describedby={describedBy}
              {...form.register("tenant")}
            />
          )}
        </Field>
      )}
      <div className="flex flex-wrap gap-2">
        <Button type="submit" busy={save.isPending}>
          {t("sources.app.save")}
        </Button>
        {stored && (
          <Button
            type="button"
            variant="danger"
            busy={remove.isPending}
            onClick={() => {
              if (confirm(t("sources.app.confirmRemove"))) remove.mutate();
            }}
          >
            {t("sources.app.remove")}
          </Button>
        )}
      </div>
    </form>
  );
}
