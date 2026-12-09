import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useForm } from "react-hook-form";
import { useTranslation } from "react-i18next";
import { z } from "zod";

import { Dialog } from "../../components/Dialog";
import { Alert, Button, Field, Input, Spinner } from "../../components/ui";
import { api, unwrap, type Schemas } from "../../lib/api/client";
import { errorMessage } from "../../lib/errors";
import { QuotaMeters } from "./QuotaMeters";

const GIB = 1024 ** 3;
const DECIMAL = /^(\d+(\.\d{1,2})?)?$/;
const WHOLE = /^\d{0,10}$/;

const quotaSchema = z
  .object({
    storage_gb: z.string().trim().regex(DECIMAL),
    images_per_month: z.string().trim().regex(WHOLE),
    video_minutes_per_month: z.string().trim().regex(WHOLE),
    ai_cost_per_month: z.string().trim().regex(DECIMAL),
    ai_currency: z
      .string()
      .trim()
      .regex(/^([A-Z]{3})?$/),
    warn_percent: z
      .string()
      .trim()
      .regex(/^(100|[1-9]\d?)$/),
  })
  .refine((values) => (values.ai_cost_per_month === "") === (values.ai_currency === ""), {
    path: ["ai_currency"],
  });

type QuotaForm = z.infer<typeof quotaSchema>;

const HINTS: Partial<Record<keyof QuotaForm, string>> = {
  ai_currency: "quotas.currencyHint",
  warn_percent: "quotas.percentHint",
};

/** Show stored limits in the form; an empty field means no limit. */
function toForm(quotas: Schemas["QuotasOut"]): QuotaForm {
  const text = (value: number | string | null) => (value === null ? "" : String(value));
  return {
    storage_gb:
      quotas.storage_bytes === null
        ? ""
        : String(Math.round((quotas.storage_bytes / GIB) * 100) / 100),
    images_per_month: text(quotas.images_per_month),
    video_minutes_per_month: text(quotas.video_minutes_per_month),
    ai_cost_per_month: text(quotas.ai_cost_per_month),
    ai_currency: text(quotas.ai_currency),
    warn_percent: String(quotas.warn_percent),
  };
}

/** Turn the form into the request body. */
function toBody(values: QuotaForm): Schemas["QuotasIn"] {
  const whole = (value: string) => (value === "" ? null : Number(value));
  return {
    storage_bytes: values.storage_gb === "" ? null : Math.round(Number(values.storage_gb) * GIB),
    images_per_month: whole(values.images_per_month),
    video_minutes_per_month: whole(values.video_minutes_per_month),
    ai_cost_per_month: values.ai_cost_per_month === "" ? null : values.ai_cost_per_month,
    ai_currency: values.ai_currency === "" ? null : values.ai_currency,
    warn_percent: Number(values.warn_percent),
  };
}

interface QuotaDialogProps {
  organization: Schemas["AdminOrganizationOut"];
  onClose: () => void;
}

/** Limits of one organization with its current use; instance admins only. */
export function QuotaDialog({ organization, onClose }: QuotaDialogProps) {
  const { t } = useTranslation();
  const queryKey = ["admin-quotas", organization.id];
  const status = useQuery({
    queryKey,
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/admin/organizations/{organization_id}/quotas", {
          params: { path: { organization_id: organization.id } },
        }),
      ),
  });
  return (
    <Dialog title={t("quotas.editTitle", { organization: organization.name })} onClose={onClose}>
      {status.isPending && <Spinner label={t("common.loading")} />}
      {status.isError && <Alert>{errorMessage(status.error, t)}</Alert>}
      {status.data && (
        <QuotaEditor
          organizationId={organization.id}
          status={status.data}
          queryKey={queryKey}
          onClose={onClose}
        />
      )}
    </Dialog>
  );
}

interface QuotaEditorProps {
  organizationId: string;
  status: Schemas["QuotaStatusOut"];
  queryKey: string[];
  onClose: () => void;
}

/** The meters and the form of the quota dialog. */
function QuotaEditor({ organizationId, status, queryKey, onClose }: QuotaEditorProps) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const form = useForm<QuotaForm>({
    resolver: zodResolver(quotaSchema),
    defaultValues: toForm(status.quotas),
  });
  const save = useMutation({
    mutationFn: (values: QuotaForm) =>
      unwrap(
        api.PUT("/api/v1/admin/organizations/{organization_id}/quotas", {
          params: { path: { organization_id: organizationId } },
          body: toBody(values),
        }),
      ),
    onSuccess: (saved) => {
      queryClient.setQueryData(queryKey, saved);
      form.reset(toForm(saved.quotas));
    },
  });
  const errors = form.formState.errors;
  const fields = [
    ["storage_gb", "quotas.storageGb", "decimal"],
    ["images_per_month", "quotas.imagesPerMonth", "numeric"],
    ["video_minutes_per_month", "quotas.videoMinutesPerMonth", "numeric"],
    ["ai_cost_per_month", "quotas.aiCostPerMonth", "decimal"],
    ["ai_currency", "quotas.aiCurrency", "text"],
    ["warn_percent", "quotas.warnPercent", "numeric"],
  ] as const;
  return (
    <div className="space-y-6">
      <QuotaMeters status={status} />
      <form
        noValidate
        className="space-y-4"
        onSubmit={(event) =>
          void form.handleSubmit((values) => {
            save.mutate(values);
          })(event)
        }
      >
        <p className="text-sm text-neutral-500">{t("quotas.emptyMeansUnlimited")}</p>
        <div className="grid gap-4 sm:grid-cols-2">
          {fields.map(([name, label, inputMode]) => (
            <Field
              key={name}
              label={t(label)}
              error={errors[name] && t(HINTS[name] ?? "quotas.numberHint")}
            >
              {(id, describedBy) => (
                <Input
                  id={id}
                  inputMode={inputMode}
                  autoComplete="off"
                  aria-describedby={describedBy}
                  {...form.register(name)}
                />
              )}
            </Field>
          ))}
        </div>
        <p className="text-sm text-neutral-500">{t("quotas.periodHint")}</p>
        {save.isError && <Alert>{errorMessage(save.error, t)}</Alert>}
        {save.isSuccess && <Alert tone="success">{t("quotas.saved")}</Alert>}
        <div className="flex justify-end gap-2">
          <Button type="button" variant="secondary" onClick={onClose}>
            {t("common.close")}
          </Button>
          <Button type="submit" busy={save.isPending}>
            {t("common.save")}
          </Button>
        </div>
      </form>
    </div>
  );
}
