import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation } from "@tanstack/react-query";
import { useForm } from "react-hook-form";
import { useTranslation } from "react-i18next";
import { z } from "zod";

import { Dialog } from "../../components/Dialog";
import { Alert, Button, Field, Input } from "../../components/ui";
import { api, unwrap } from "../../lib/api/client";
import { errorMessage } from "../../lib/errors";
import { type Connection, Detail, type Provider, useStoreSettings } from "./aiShared";

const connectionSchema = z.object({
  name: z.string().trim().max(100),
  base_url: z.union([z.literal(""), z.url({ protocol: /^https?$/ })]),
  api_key: z.string().trim().max(4096),
});

type ConnectionValues = z.infer<typeof connectionSchema>;

/** Dialog that connects a provider or changes its key; servers also have a name and an address. */
export function ConnectionDialog({
  provider,
  connection,
  onClose,
}: {
  provider: Provider;
  connection?: Connection;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const service = t(`ai.providers.${provider.provider}`);
  return (
    <Dialog
      title={t(connection ? "ai.editConnection" : "ai.newConnection", { provider: service })}
      onClose={onClose}
    >
      <ConnectionForm provider={provider} connection={connection} onDone={onClose} />
    </Dialog>
  );
}

/** Address and write-only key of a connection. */
function ConnectionForm({
  provider,
  connection,
  onDone,
}: {
  provider: Provider;
  connection?: Connection;
  onDone: () => void;
}) {
  const { t } = useTranslation();
  const store = useStoreSettings();
  const server = provider.default_base_url === null;
  const stored = connection?.origin === "database";
  const form = useForm<ConnectionValues>({
    resolver: zodResolver(connectionSchema),
    defaultValues: {
      name: connection?.name ?? "",
      base_url: server ? (connection?.base_url ?? "") : "",
      api_key: "",
    },
  });
  const save = useMutation({
    mutationFn: (values: ConnectionValues) => {
      const body = {
        name: values.name || null,
        base_url: values.base_url || null,
        api_key: values.api_key || null,
      };
      return connection
        ? unwrap(
            api.PUT("/api/v1/admin/providers/connections/{connection_id}", {
              params: { path: { connection_id: connection.id } },
              body,
            }),
          )
        : unwrap(
            api.POST("/api/v1/admin/providers/connections", {
              body: { ...body, provider: provider.provider },
            }),
          );
    },
    onSuccess: async (settings) => {
      onDone();
      await store(settings);
    },
  });
  const remove = useMutation({
    mutationFn: (id: string) =>
      unwrap(
        api.DELETE("/api/v1/admin/providers/connections/{connection_id}", {
          params: { path: { connection_id: id } },
        }),
      ),
    onSuccess: async () => {
      onDone();
      await store();
    },
  });
  const errors = form.formState.errors;
  const error = save.error ?? remove.error;
  let keyHint = t(provider.requires_key ? "ai.apiKeyHint" : "ai.apiKeyOptional");
  if (stored && connection.has_key) keyHint = t(server ? "ai.apiKeyKeepServer" : "ai.apiKeyKeep");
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
      {connection?.origin === "config" && (
        <p className="text-sm text-neutral-600 dark:text-neutral-300">{t("ai.fromConfigHint")}</p>
      )}
      {server ? (
        <>
          <Field
            label={t("ai.endpoint")}
            hint={t(`ai.addressHints.${provider.provider}`)}
            error={errors.base_url && t("ai.addressInvalid")}
          >
            {(id, describedBy) => (
              <Input
                id={id}
                type="url"
                autoComplete="off"
                aria-describedby={describedBy}
                {...form.register("base_url")}
              />
            )}
          </Field>
          <Field
            label={t("ai.connectionName")}
            hint={t("ai.connectionNameHint")}
            error={errors.name && t("validation.lengthOptional", { max: 100 })}
          >
            {(id, describedBy) => (
              <Input
                id={id}
                autoComplete="off"
                aria-describedby={describedBy}
                {...form.register("name")}
              />
            )}
          </Field>
        </>
      ) : (
        <dl className="text-sm">
          <Detail term={t("ai.endpoint")}>
            {connection?.base_url ?? provider.default_base_url}
          </Detail>
        </dl>
      )}
      <Field label={t("ai.apiKey")} hint={keyHint}>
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
      <div className="flex flex-wrap gap-2">
        <Button type="submit" busy={save.isPending}>
          {t("ai.testAndSave")}
        </Button>
        {stored && (
          <Button
            variant="danger"
            busy={remove.isPending}
            onClick={() => {
              const question = connection.in_config ? "ai.confirmUseConfig" : "ai.confirmRemove";
              if (confirm(t(question))) remove.mutate(connection.id);
            }}
          >
            {t(connection.in_config ? "ai.useConfig" : "common.remove")}
          </Button>
        )}
      </div>
    </form>
  );
}
