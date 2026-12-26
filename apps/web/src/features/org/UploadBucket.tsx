import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { useForm, useWatch } from "react-hook-form";
import { useTranslation } from "react-i18next";
import { z } from "zod";

import { Alert, Button, Field, Input } from "../../components/ui";
import { api, type Schemas, unwrap } from "../../lib/api/client";
import { errorMessage } from "../../lib/errors";
import { AccessFields, orgPath, useRefresh } from "./sourceShared";

type Storage = Schemas["UploadStorageOut"];
type Report = Schemas["UploadBucketReport"];

const bucketSchema = z
  .object({
    endpoint: z.url({ protocol: /^https?$/ }),
    region: z.string().trim().min(1).max(64),
    bucket: z.string().trim().min(3).max(63),
    path_style: z.boolean(),
    access_key: z.string().trim().max(256),
    secret_key: z.string().trim().max(256),
  })
  .refine((values) => (values.access_key === "") === (values.secret_key === ""), {
    path: ["secret_key"],
  });

type BucketValues = z.infer<typeof bucketSchema>;

interface ChoiceValues {
  move_uploads: boolean;
  add_existing: boolean;
  access: Schemas["SourceAccess"];
  group_ids: string[];
}

/** Return the request values of a bucket; empty keys keep the stored ones. */
function bucketBody({ access_key, secret_key, ...bucket }: BucketValues) {
  return { ...bucket, access_key: access_key || null, secret_key: secret_key || null };
}

/** Test an external bucket, then ask what happens to current uploads and existing photos. */
export function UploadBucket({
  orgId,
  storage,
  onDone,
}: {
  orgId: string;
  storage: Storage;
  onDone: () => void;
}) {
  const [values, setValues] = useState<BucketValues>({
    endpoint: storage.endpoint ?? "",
    region: storage.region ?? "us-east-1",
    bucket: storage.bucket ?? "",
    path_style: storage.path_style ?? true,
    access_key: "",
    secret_key: "",
  });
  const [report, setReport] = useState<Report>();
  if (report) {
    return (
      <BucketChoices
        orgId={orgId}
        values={values}
        report={report}
        onBack={() => {
          setReport(undefined);
        }}
        onDone={onDone}
      />
    );
  }
  return (
    <BucketForm
      orgId={orgId}
      values={values}
      hasKeys={storage.type === "external"}
      onTested={(tested, result) => {
        setValues(tested);
        setReport(result);
      }}
    />
  );
}

/** Address and keys of the bucket; the next step opens only after a successful test. */
function BucketForm({
  orgId,
  values,
  hasKeys,
  onTested,
}: {
  orgId: string;
  values: BucketValues;
  hasKeys: boolean;
  onTested: (values: BucketValues, report: Report) => void;
}) {
  const { t } = useTranslation();
  const form = useForm<BucketValues>({
    resolver: zodResolver(bucketSchema),
    defaultValues: values,
  });
  const check = useMutation({
    mutationFn: (bucket: BucketValues) =>
      unwrap(
        api.POST("/api/v1/orgs/{org_id}/upload-storage/check", {
          ...orgPath(orgId),
          body: bucketBody(bucket),
        }),
      ),
    onSuccess: (report, bucket) => {
      onTested(bucket, report);
    },
  });
  const errors = form.formState.errors;
  const text = (
    field: Exclude<keyof BucketValues, "path_style">,
    label: string,
    { type = "text", hint, error }: { type?: string; hint?: string; error?: string } = {},
  ) => (
    <Field label={label} hint={hint} error={errors[field] && (error ?? t("validation.required"))}>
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
    <form
      noValidate
      className="grid gap-4 sm:grid-cols-2"
      onSubmit={(event) =>
        void form.handleSubmit((bucket) => {
          check.mutate(bucket);
        })(event)
      }
    >
      <p className="text-sm text-neutral-600 sm:col-span-2 dark:text-neutral-300">
        {t("sources.upload.externalHint")}
      </p>
      {check.error && (
        <div className="sm:col-span-2">
          <Alert>{errorMessage(check.error, t)}</Alert>
        </div>
      )}
      <div className="sm:col-span-2">
        {text("endpoint", t("sources.endpoint"), {
          type: "url",
          hint: t("sources.endpointHint"),
          error: t("sources.upload.endpointInvalid"),
        })}
      </div>
      {text("bucket", t("sources.bucket"))}
      {text("region", t("sources.region"))}
      {text("access_key", t("sources.accessKey"), {
        hint: hasKeys ? t("sources.upload.keysKept") : undefined,
      })}
      {text("secret_key", t("sources.secretKey"), {
        type: "password",
        error: t("sources.upload.bothKeys"),
      })}
      <label className="flex items-center gap-2 text-sm sm:col-span-2">
        <input type="checkbox" {...form.register("path_style")} />
        {t("sources.pathStyle")}
      </label>
      <div className="sm:col-span-2">
        <Button type="submit" busy={check.isPending}>
          {t("sources.upload.test")}
        </Button>
      </div>
    </form>
  );
}

/** Questions about the current uploads and about the photos that the bucket already holds. */
function BucketChoices({
  orgId,
  values,
  report,
  onBack,
  onDone,
}: {
  orgId: string;
  values: BucketValues;
  report: Report;
  onBack: () => void;
  onDone: () => void;
}) {
  const { t } = useTranslation();
  const refresh = useRefresh(orgId);
  const form = useForm<ChoiceValues>({
    defaultValues: {
      move_uploads: false,
      add_existing: false,
      access: "organization",
      group_ids: [],
    },
  });
  const save = useMutation({
    mutationFn: ({ move_uploads, add_existing, ...sharing }: ChoiceValues) =>
      unwrap(
        api.PUT("/api/v1/orgs/{org_id}/upload-storage", {
          ...orgPath(orgId),
          body: {
            type: "external",
            ...bucketBody(values),
            move_uploads,
            add_existing: add_existing ? sharing : null,
          },
        }),
      ),
    onSuccess: onDone,
    onSettled: refresh,
  });
  const [adding, access] = useWatch({ control: form.control, name: ["add_existing", "access"] });
  const existing = report.existing_files > 0 && !report.already_source;
  return (
    <form
      className="space-y-4"
      onSubmit={(event) =>
        void form.handleSubmit((choices) => {
          save.mutate(choices);
        })(event)
      }
    >
      <Alert tone="success">{t("sources.upload.testPassed", { bucket: values.bucket })}</Alert>
      {save.error && <Alert>{errorMessage(save.error, t)}</Alert>}
      {report.movable_files > 0 && (
        <label className="flex items-start gap-2 text-sm">
          <input type="checkbox" className="mt-0.5" {...form.register("move_uploads")} />
          <span>
            {t("sources.upload.move", { count: report.movable_files })}
            <span className="block text-neutral-500">{t("sources.upload.moveHint")}</span>
          </span>
        </label>
      )}
      {existing && (
        <label className="flex items-start gap-2 text-sm">
          <input type="checkbox" className="mt-0.5" {...form.register("add_existing")} />
          <span>
            {t(report.existing_more ? "sources.upload.addMany" : "sources.upload.add", {
              count: report.existing_files,
            })}
            <span className="block text-neutral-500">{t("sources.upload.addHint")}</span>
          </span>
        </label>
      )}
      {existing && adding && (
        <AccessFields
          orgId={orgId}
          access={access}
          accessField={form.register("access")}
          groupField={form.register("group_ids")}
        />
      )}
      <p className="text-sm text-neutral-600 dark:text-neutral-300">
        {t("sources.upload.backupHint")}
      </p>
      <div className="flex flex-wrap gap-2">
        <Button type="submit" busy={save.isPending}>
          {t("sources.upload.save")}
        </Button>
        <Button variant="secondary" onClick={onBack}>
          {t("sources.upload.back")}
        </Button>
      </div>
    </form>
  );
}
