import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useParams } from "@tanstack/react-router";
import { useState } from "react";
import { type UseFormRegisterReturn, useForm, useWatch } from "react-hook-form";
import { useTranslation } from "react-i18next";
import { z } from "zod";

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
import { formatDateTime } from "../../lib/format";
import { useOrganization } from "../../lib/session";

type Source = Schemas["SourceOut"];
type Access = Schemas["SourceAccess"];

const name = z.string().trim().min(1).max(200);
const localSchema = z.object({
  name,
  root_id: z.string().min(1),
  subpath: z.string().max(4096),
  access: z.enum(["organization", "restricted"]),
  group_ids: z.array(z.string()),
});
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

type LocalValues = z.infer<typeof localSchema>;
type S3Values = z.infer<typeof s3Schema>;

/** Sources of an organization: server folders and external buckets; admins only. */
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
        <SourceList orgId={organization.id} />
        <AddLocalSource orgId={organization.id} />
        <AddS3Source orgId={organization.id} />
        <JobList orgId={organization.id} />
      </div>
    </>
  );
}

/** Return the path parameters of an organization. */
function orgPath(orgId: string) {
  return { params: { path: { org_id: orgId } } };
}

/** Refresh sources, jobs and assets after a change. */
function useRefresh(orgId: string) {
  const queryClient = useQueryClient();
  return async () => {
    await Promise.all(
      ["sources", "jobs", "assets"].map((key) =>
        queryClient.invalidateQueries({ queryKey: [key, orgId] }),
      ),
    );
  };
}

/** Sources with their state and actions. */
function SourceList({ orgId }: { orgId: string }) {
  const { t, i18n } = useTranslation();
  const refresh = useRefresh(orgId);
  const [notice, setNotice] = useState<string>();
  const sources = useQuery({
    queryKey: ["sources", orgId],
    queryFn: () => unwrap(api.GET("/api/v1/orgs/{org_id}/sources", orgPath(orgId))),
  });
  const sourcePath = (source: Source) => ({
    params: { path: { org_id: orgId, source_id: source.id } },
  });
  const action = useMutation({
    mutationFn: async ({ kind, source }: { kind: string; source: Source }) => {
      setNotice(undefined);
      if (kind === "sync") {
        await unwrap(
          api.POST("/api/v1/orgs/{org_id}/sources/{source_id}/sync", sourcePath(source)),
        );
        setNotice(t("sources.syncQueued", { name: source.name }));
      } else if (kind === "test") {
        await unwrap(
          api.POST("/api/v1/orgs/{org_id}/sources/{source_id}/test", sourcePath(source)),
        );
        setNotice(t("sources.testPassed", { name: source.name }));
      } else if (kind === "pause") {
        await unwrap(
          api.PATCH("/api/v1/orgs/{org_id}/sources/{source_id}", {
            ...sourcePath(source),
            body: { paused: source.status !== "paused" },
          }),
        );
      } else {
        await unwrap(api.DELETE("/api/v1/orgs/{org_id}/sources/{source_id}", sourcePath(source)));
      }
    },
    onSettled: refresh,
  });

  return (
    <Card title={t("sources.list")}>
      {action.error && <Alert>{errorMessage(action.error, t)}</Alert>}
      {notice && <Alert tone="success">{notice}</Alert>}
      {sources.isPending && <Spinner label={t("common.loading")} />}
      {sources.data?.length === 0 && (
        <p className="text-sm text-neutral-600 dark:text-neutral-300">{t("sources.none")}</p>
      )}
      <ul className="divide-y divide-neutral-200 dark:divide-neutral-800">
        {sources.data?.map((source) => (
          <li key={source.id} className="flex flex-wrap items-center gap-3 py-3">
            <div className="min-w-0 flex-1">
              <p className="truncate text-sm font-medium">{source.name}</p>
              <p className="text-sm text-neutral-500">
                {t(`sources.kinds.${source.kind}`)} · {t(`sources.statuses.${source.status}`)}
                {source.access === "restricted" && ` · ${t("sources.restricted")}`}
                {source.last_sync_at &&
                  ` · ${t("sources.lastSync", { time: formatDateTime(source.last_sync_at, i18n.language) })}`}
              </p>
              {source.last_error_code && (
                <p className="text-sm text-red-600 dark:text-red-400">
                  {t(`errors.${source.last_error_code}`, {
                    defaultValue: t("sources.errorCode", { code: source.last_error_code }),
                  })}
                </p>
              )}
            </div>
            {source.kind !== "managed" && (
              <div className="flex flex-wrap gap-2">
                {(["sync", "test", "pause", "delete"] as const).map((kind) => (
                  <Button
                    key={kind}
                    variant={kind === "delete" ? "danger" : "secondary"}
                    busy={
                      action.isPending &&
                      action.variables.kind === kind &&
                      action.variables.source.id === source.id
                    }
                    onClick={() => {
                      if (
                        kind !== "delete" ||
                        confirm(t("sources.confirmDelete", { name: source.name }))
                      ) {
                        action.mutate({ kind, source });
                      }
                    }}
                  >
                    {kind === "pause" && source.status === "paused"
                      ? t("sources.actions.resume")
                      : t(`sources.actions.${kind}`)}
                  </Button>
                ))}
              </div>
            )}
          </li>
        ))}
      </ul>
    </Card>
  );
}

/** Access level and groups of a new source. */
function AccessFields({
  orgId,
  access,
  accessField,
  groupField,
}: {
  orgId: string;
  access: Access;
  accessField: UseFormRegisterReturn;
  groupField: UseFormRegisterReturn;
}) {
  const { t } = useTranslation();
  const groups = useQuery({
    queryKey: ["groups", orgId],
    queryFn: () => unwrap(api.GET("/api/v1/orgs/{org_id}/groups", orgPath(orgId))),
  });
  return (
    <>
      <Field label={t("sources.access")}>
        {(id) => (
          <Select id={id} {...accessField}>
            <option value="organization">{t("sources.accessOrganization")}</option>
            <option value="restricted">{t("sources.accessRestricted")}</option>
          </Select>
        )}
      </Field>
      {access === "restricted" && (
        <fieldset className="space-y-2">
          <legend className="text-sm font-medium">{t("sources.groups")}</legend>
          {groups.data?.length === 0 && (
            <p className="text-sm text-neutral-500">{t("sources.noGroups")}</p>
          )}
          {groups.data?.map((group) => (
            <label key={group.id} className="flex items-center gap-2 text-sm">
              <input type="checkbox" value={group.id} {...groupField} />
              {group.name}
            </label>
          ))}
        </fieldset>
      )}
    </>
  );
}

/** Form that adds a folder of a configured server root. */
function AddLocalSource({ orgId }: { orgId: string }) {
  const { t } = useTranslation();
  const refresh = useRefresh(orgId);
  const roots = useQuery({
    queryKey: ["local-roots", orgId],
    queryFn: () => unwrap(api.GET("/api/v1/orgs/{org_id}/local-roots", orgPath(orgId))),
  });
  const form = useForm<LocalValues>({
    resolver: zodResolver(localSchema),
    defaultValues: { name: "", root_id: "", subpath: "", access: "organization", group_ids: [] },
  });
  const create = useMutation({
    mutationFn: (values: LocalValues) =>
      unwrap(
        api.POST("/api/v1/orgs/{org_id}/sources", {
          ...orgPath(orgId),
          body: { kind: "local", ...values },
        }),
      ),
    onSuccess: () => {
      form.reset();
    },
    onSettled: refresh,
  });
  const access = useWatch({ control: form.control, name: "access" });
  if (roots.isPending) return null;
  return (
    <Card title={t("sources.addLocal")}>
      {roots.data?.length ? (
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
          <Field
            label={t("sources.name")}
            error={form.formState.errors.name && t("validation.required")}
          >
            {(id, describedBy) => (
              <Input id={id} aria-describedby={describedBy} {...form.register("name")} />
            )}
          </Field>
          <Field
            label={t("sources.root")}
            error={form.formState.errors.root_id && t("validation.required")}
          >
            {(id, describedBy) => (
              <Select id={id} aria-describedby={describedBy} {...form.register("root_id")}>
                <option value="">{t("sources.chooseRoot")}</option>
                {roots.data.map((root) => (
                  <option key={root.id} value={root.id}>
                    {root.display_name}
                  </option>
                ))}
              </Select>
            )}
          </Field>
          <Field label={t("sources.subpath")} hint={t("sources.subpathHint")}>
            {(id, describedBy) => (
              <Input id={id} aria-describedby={describedBy} {...form.register("subpath")} />
            )}
          </Field>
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
      ) : (
        <p className="text-sm text-neutral-600 dark:text-neutral-300">{t("sources.noRoots")}</p>
      )}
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

/** Recent background jobs with a retry for failed ones. */
function JobList({ orgId }: { orgId: string }) {
  const { t, i18n } = useTranslation();
  const refresh = useRefresh(orgId);
  const jobs = useQuery({
    queryKey: ["jobs", orgId],
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/orgs/{org_id}/jobs", {
          params: { path: { org_id: orgId }, query: { limit: 20 } },
        }),
      ),
    refetchInterval: 5000,
  });
  const retry = useMutation({
    mutationFn: (jobId: string) =>
      unwrap(
        api.POST("/api/v1/orgs/{org_id}/jobs/{job_id}/retry", {
          params: { path: { org_id: orgId, job_id: jobId } },
        }),
      ),
    onSettled: refresh,
  });
  return (
    <Card title={t("jobs.title")}>
      {retry.error && <Alert>{errorMessage(retry.error, t)}</Alert>}
      {jobs.data?.items.length === 0 && (
        <p className="text-sm text-neutral-600 dark:text-neutral-300">{t("jobs.none")}</p>
      )}
      <ul className="divide-y divide-neutral-200 dark:divide-neutral-800">
        {jobs.data?.items.map((job) => (
          <li key={job.id} className="flex flex-wrap items-center gap-3 py-2 text-sm">
            <span className="min-w-0 flex-1 truncate">
              {t(`jobs.kinds.${job.kind}`, { defaultValue: job.kind })}
            </span>
            <span className="text-neutral-500">
              {formatDateTime(job.created_at, i18n.language)}
            </span>
            <span>
              {t(`jobs.states.${job.state}`)}
              {job.error_code &&
                ` (${t(`errors.${job.error_code}`, { defaultValue: job.error_code })})`}
            </span>
            {job.state === "failed" && (
              <Button
                variant="secondary"
                onClick={() => {
                  retry.mutate(job.id);
                }}
              >
                {t("jobs.retry")}
              </Button>
            )}
          </li>
        ))}
      </ul>
    </Card>
  );
}
