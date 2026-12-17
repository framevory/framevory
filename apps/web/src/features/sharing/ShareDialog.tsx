import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useForm } from "react-hook-form";
import { useTranslation } from "react-i18next";
import { z } from "zod";

import { Dialog } from "../../components/Dialog";
import { Alert, Button, CopyField, Field, Input, Spinner } from "../../components/ui";
import { api, type Schemas, unwrap } from "../../lib/api/client";
import { errorMessage } from "../../lib/errors";
import { formatDateTime } from "../../lib/format";
import { type Policies, usePolicies } from "../../lib/policies";
import type { Organization } from "../../lib/session";

export interface ShareTarget {
  type: Schemas["ShareTarget"];
  id: string;
  name: string;
}

const MIN_PASSWORD = 8;

/** Return the form rules that the organization's policies set. */
function shareSchema(policies: Policies) {
  const password = z
    .string()
    .refine((value) =>
      value.length === 0 ? !policies.share_password_required : value.length >= MIN_PASSWORD,
    );
  return z.object({
    days: z.coerce.number<string>().int().min(1).max(policies.share_max_days),
    password,
    allowDownload: z.boolean(),
  });
}

/** Dialog that creates a link for people outside the organization. */
export function ShareDialog({
  organization,
  target,
  onClose,
}: {
  organization: Organization;
  target: ShareTarget;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const policies = usePolicies(organization.id);
  return (
    <Dialog title={t("sharing.titleFor", { name: target.name })} onClose={onClose}>
      {policies.isPending && <Spinner label={t("common.loading")} />}
      {policies.isError && <Alert>{errorMessage(policies.error, t)}</Alert>}
      {policies.data && (
        <ShareForm organization={organization} target={target} policies={policies.data} />
      )}
    </Dialog>
  );
}

/** Link options, then the link itself once it exists. */
function ShareForm({
  organization,
  target,
  policies,
}: {
  organization: Organization;
  target: ShareTarget;
  policies: Policies;
}) {
  const { t, i18n } = useTranslation();
  const queryClient = useQueryClient();
  const schema = shareSchema(policies);
  const form = useForm<z.input<typeof schema>, unknown, z.output<typeof schema>>({
    resolver: zodResolver(schema),
    defaultValues: {
      days: String(Math.min(7, policies.share_max_days)),
      password: "",
      allowDownload: false,
    },
  });
  const create = useMutation({
    mutationFn: (values: z.output<typeof schema>) =>
      unwrap(
        api.POST("/api/v1/orgs/{org_id}/shares", {
          params: { path: { org_id: organization.id } },
          body: {
            target_type: target.type,
            target_id: target.id,
            expires_in_days: values.days,
            password: values.password || null,
            allow_download: values.allowDownload,
          },
        }),
      ),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["shares", organization.id] }),
  });

  if (!policies.sharing_enabled) return <Alert tone="info">{t("errors.sharing_disabled")}</Alert>;
  if (create.data) {
    return (
      <div className="space-y-4">
        <Alert tone="success">
          {t("sharing.created", { date: formatDateTime(create.data.expires_at, i18n.language) })}
        </Alert>
        <CopyField
          label={t("sharing.link")}
          value={create.data.url}
          copyLabel={t("common.copy")}
          copiedLabel={t("common.copied")}
        />
        <p className="text-sm text-neutral-600 dark:text-neutral-300">{t("sharing.onlyOnce")}</p>
      </div>
    );
  }
  const errors = form.formState.errors;
  return (
    <form
      noValidate
      className="space-y-4"
      onSubmit={(event) =>
        void form.handleSubmit((values) => {
          create.mutate(values);
        })(event)
      }
    >
      <p className="text-sm text-neutral-600 dark:text-neutral-300">{t("sharing.intro")}</p>
      <Field
        label={t("sharing.days")}
        hint={t("sharing.daysHint", { max: policies.share_max_days })}
        error={errors.days && t("sharing.daysError", { max: policies.share_max_days })}
      >
        {(id, describedBy) => (
          <Input
            id={id}
            type="number"
            inputMode="numeric"
            min={1}
            max={policies.share_max_days}
            data-autofocus
            aria-describedby={describedBy}
            {...form.register("days")}
          />
        )}
      </Field>
      <Field
        label={
          policies.share_password_required ? t("sharing.password") : t("sharing.passwordOptional")
        }
        hint={t("sharing.passwordHint", { count: MIN_PASSWORD })}
        error={errors.password && t("sharing.passwordError", { count: MIN_PASSWORD })}
      >
        {(id, describedBy) => (
          <Input
            id={id}
            type="password"
            autoComplete="new-password"
            aria-describedby={describedBy}
            {...form.register("password")}
          />
        )}
      </Field>
      <label className="flex items-center gap-2 text-sm">
        <input type="checkbox" {...form.register("allowDownload")} />
        {t("sharing.allowDownload")}
      </label>
      {create.isError && <Alert>{errorMessage(create.error, t)}</Alert>}
      <div className="flex justify-end">
        <Button type="submit" busy={create.isPending}>
          {t("sharing.create")}
        </Button>
      </div>
    </form>
  );
}
