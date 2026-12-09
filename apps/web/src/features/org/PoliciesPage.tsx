import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useParams } from "@tanstack/react-router";
import type { InputHTMLAttributes } from "react";
import { useForm } from "react-hook-form";
import { useTranslation } from "react-i18next";
import { z } from "zod";

import { Alert, Button, Card, Field, Input, PageHeader, Spinner } from "../../components/ui";
import { api, unwrap } from "../../lib/api/client";
import { errorMessage } from "../../lib/errors";
import { type Policies, policiesKey, usePolicies } from "../../lib/policies";
import type { Organization } from "../../lib/session";
import { OrgPage } from "../library/OrgPage";

const schema = z.object({
  sharing_enabled: z.boolean(),
  share_password_required: z.boolean(),
  share_max_days: z.coerce.number<string>().int().min(1).max(365),
  viewer_downloads: z.boolean(),
  people_tags_enabled: z.boolean(),
});

/** Organization rules for sharing, downloads and people tags; admins only. */
export function PoliciesPage() {
  const { orgSlug } = useParams({ from: "/org-admin/$orgSlug/policies" });
  return (
    <OrgPage orgSlug={orgSlug}>
      {(organization) => <PoliciesView organization={organization} />}
    </OrgPage>
  );
}

/** Load the policies and show the form. */
function PoliciesView({ organization }: { organization: Organization }) {
  const { t } = useTranslation();
  const policies = usePolicies(organization.id);
  if (organization.role !== "admin") return <Alert>{t("errors.forbidden")}</Alert>;
  return (
    <>
      <PageHeader title={t("nav.policies")} />
      {policies.isPending && <Spinner label={t("common.loading")} />}
      {policies.isError && <Alert>{errorMessage(policies.error, t)}</Alert>}
      {policies.data && <PoliciesForm organization={organization} policies={policies.data} />}
    </>
  );
}

/** One checkbox with a label and an explanation. */
function Toggle({
  label,
  hint,
  input,
}: {
  label: string;
  hint: string;
  input: InputHTMLAttributes<HTMLInputElement>;
}) {
  return (
    <label className="flex items-start gap-3 text-sm">
      <input type="checkbox" className="mt-0.5" {...input} />
      <span>
        <span className="block font-medium">{label}</span>
        <span className="text-neutral-600 dark:text-neutral-300">{hint}</span>
      </span>
    </label>
  );
}

/** Form with every policy of the organization. */
function PoliciesForm({
  organization,
  policies,
}: {
  organization: Organization;
  policies: Policies;
}) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const form = useForm<z.input<typeof schema>, unknown, z.output<typeof schema>>({
    resolver: zodResolver(schema),
    defaultValues: { ...policies, share_max_days: String(policies.share_max_days) },
  });
  const save = useMutation({
    mutationFn: (body: z.output<typeof schema>) =>
      unwrap(
        api.PUT("/api/v1/orgs/{org_id}/policies", {
          params: { path: { org_id: organization.id } },
          body,
        }),
      ),
    onSuccess: (saved) => {
      queryClient.setQueryData(policiesKey(organization.id), saved);
      form.reset({ ...saved, share_max_days: String(saved.share_max_days) });
    },
  });
  return (
    <form
      noValidate
      className="space-y-6"
      onSubmit={(event) =>
        void form.handleSubmit((values) => {
          save.mutate(values);
        })(event)
      }
    >
      <Card title={t("policies.sharing")}>
        <div className="space-y-4">
          <Toggle
            label={t("policies.sharingEnabled")}
            hint={t("policies.sharingEnabledHint")}
            input={form.register("sharing_enabled")}
          />
          <Toggle
            label={t("policies.passwordRequired")}
            hint={t("policies.passwordRequiredHint")}
            input={form.register("share_password_required")}
          />
          <Field
            label={t("policies.maxDays")}
            hint={t("policies.maxDaysHint")}
            error={form.formState.errors.share_max_days && t("policies.maxDaysHint")}
          >
            {(id, describedBy) => (
              <Input
                id={id}
                type="number"
                inputMode="numeric"
                min={1}
                max={365}
                className="max-w-32"
                aria-describedby={describedBy}
                {...form.register("share_max_days")}
              />
            )}
          </Field>
        </div>
      </Card>
      <Card title={t("policies.access")}>
        <div className="space-y-4">
          <Toggle
            label={t("policies.viewerDownloads")}
            hint={t("policies.viewerDownloadsHint")}
            input={form.register("viewer_downloads")}
          />
          <Toggle
            label={t("policies.peopleTags")}
            hint={t("policies.peopleTagsHint")}
            input={form.register("people_tags_enabled")}
          />
        </div>
      </Card>
      {save.isError && <Alert>{errorMessage(save.error, t)}</Alert>}
      {save.isSuccess && !form.formState.isDirty && (
        <Alert tone="success">{t("policies.saved")}</Alert>
      )}
      <div className="flex justify-end">
        <Button type="submit" busy={save.isPending}>
          {t("common.save")}
        </Button>
      </div>
    </form>
  );
}
