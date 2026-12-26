import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation } from "@tanstack/react-query";
import { useParams } from "@tanstack/react-router";
import { useForm, useWatch } from "react-hook-form";
import { useTranslation } from "react-i18next";
import { z } from "zod";

import { Alert, Button, Card, Field, Input, PageHeader, Spinner } from "../../components/ui";
import { api, unwrap } from "../../lib/api/client";
import { errorMessage } from "../../lib/errors";
import { useOrganization } from "../../lib/session";
import { ConnectResult, UpstreamGroups } from "./CloudSources";
import { ConnectionBadge } from "./ConnectionBadge";
import { ExternalSources } from "./ExternalSources";
import { AccessFields, orgPath, useRefresh } from "./sourceShared";

const name = z.string().trim().min(1).max(200);
const s3Schema = z.object({
  name,
  endpoint: z.url(),
  region: z.string().trim().min(1).max(64),
  bucket: z.string().trim().min(3).max(63),
  prefix: z.string().max(1024),
  path_style: z.boolean(),
  access_key: z.string().min(1).max(256),
  secret_key: z.string().min(1).max(256),
  access: z.enum(["organization", "restricted"]),
  group_ids: z.array(z.string()),
});

type S3Values = z.infer<typeof s3Schema>;

/** Upload storage and external sources of an organization; admins only. */
export function SourcesPage() {
  const { t } = useTranslation();
  const { orgSlug } = useParams({ from: "/org-admin/$orgSlug/sources" });
  const { organization, isPending } = useOrganization(orgSlug);
  if (isPending) return <Spinner label={t("common.loading")} />;
  if (!organization) return <Alert>{t("errors.not_found")}</Alert>;
  if (organization.role !== "admin") return <Alert>{t("errors.forbidden")}</Alert>;
  return (
    <>
      <PageHeader title={t("sources.title", { organization: organization.name })} />
      <div className="space-y-6">
        <ConnectResult />
        <StorageCard />
        <ExternalSources orgId={organization.id} />
        <UpstreamGroups orgId={organization.id} />
        <AddS3Source orgId={organization.id} />
      </div>
    </>
  );
}

/** Where uploads of the organization are stored. */
function StorageCard() {
  const { t } = useTranslation();
  return (
    <Card title={t("sources.storage")}>
      <div className="flex flex-wrap items-center gap-3">
        <h3 className="text-sm font-semibold">{t("sources.kinds.managed")}</h3>
        <ConnectionBadge connected />
        <p className="text-sm text-neutral-500">{t("sources.internalStorage")}</p>
      </div>
      <p className="mt-2 text-sm text-neutral-600 dark:text-neutral-300">
        {t("sources.storageHint")}
      </p>
    </Card>
  );
}

/** Form that adds an external S3-compatible bucket. */
function AddS3Source({ orgId }: { orgId: string }) {
  const { t } = useTranslation();
  const refresh = useRefresh(orgId);
  const form = useForm<S3Values>({
    resolver: zodResolver(s3Schema),
    defaultValues: {
      name: "",
      endpoint: "",
      region: "us-east-1",
      bucket: "",
      prefix: "",
      path_style: true,
      access_key: "",
      secret_key: "",
      access: "organization",
      group_ids: [],
    },
  });
  const create = useMutation({
    mutationFn: (values: S3Values) =>
      unwrap(
        api.POST("/api/v1/orgs/{org_id}/sources", {
          ...orgPath(orgId),
          body: { kind: "s3", ...values },
        }),
      ),
    onSuccess: () => {
      form.reset();
    },
    onSettled: refresh,
  });
  const access = useWatch({ control: form.control, name: "access" });
  const errors = form.formState.errors;
  const text = (field: keyof S3Values, label: string, type = "text", hint?: string) => (
    <Field label={label} hint={hint} error={errors[field] && t("validation.required")}>
      {(id, describedBy) => (
        <Input
          id={id}
          type={type}
          autoComplete="off"
          aria-describedby={describedBy}
          {...form.register(field)}
        />
      )}
    </Field>
  );
  return (
    <Card title={t("sources.addS3")}>
      <form
        noValidate
        className="grid gap-4 sm:grid-cols-2"
        onSubmit={(event) =>
          void form.handleSubmit((values) => {
            create.mutate(values);
          })(event)
        }
      >
        {create.error && (
          <div className="sm:col-span-2">
            <Alert>{errorMessage(create.error, t)}</Alert>
          </div>
        )}
        {text("name", t("sources.name"))}
        {text("endpoint", t("sources.endpoint"), "url", t("sources.endpointHint"))}
        {text("bucket", t("sources.bucket"))}
        {text("region", t("sources.region"))}
        {text("prefix", t("sources.prefix"), "text", t("sources.prefixHint"))}
        {text("access_key", t("sources.accessKey"))}
        {text("secret_key", t("sources.secretKey"), "password")}
        <label className="flex items-center gap-2 self-end text-sm">
          <input type="checkbox" {...form.register("path_style")} />
          {t("sources.pathStyle")}
        </label>
        <AccessFields
          orgId={orgId}
          access={access}
          accessField={form.register("access")}
          groupField={form.register("group_ids")}
        />
        <div className="sm:col-span-2">
          <Button type="submit" busy={create.isPending}>
            {t("sources.add")}
          </Button>
        </div>
      </form>
    </Card>
  );
}
