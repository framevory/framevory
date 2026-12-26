import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery } from "@tanstack/react-query";
import { useForm, useWatch } from "react-hook-form";
import { useTranslation } from "react-i18next";
import { z } from "zod";

import { Dialog } from "../../components/Dialog";
import { Alert, Button, Field, Input, Select, Spinner } from "../../components/ui";
import { api, unwrap } from "../../lib/api/client";
import { errorMessage } from "../../lib/errors";
import { AccessFields, orgPath, useRefresh } from "./sourceShared";

const localSchema = z.object({
  name: z.string().trim().min(1).max(200),
  root_id: z.string().min(1),
  subpath: z.string().max(4096),
  access: z.enum(["organization", "restricted"]),
  group_ids: z.array(z.string()),
});

type LocalValues = z.infer<typeof localSchema>;

/** Dialog that adds a folder of a configured server root. */
export function LocalSourceDialog({ orgId, onClose }: { orgId: string; onClose: () => void }) {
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
    onSuccess: onClose,
    onSettled: refresh,
  });
  const access = useWatch({ control: form.control, name: "access" });
  return (
    <Dialog title={t("sources.addLocal")} onClose={onClose}>
      {roots.isPending && <Spinner label={t("common.loading")} />}
      {roots.isError && <Alert>{errorMessage(roots.error, t)}</Alert>}
      {roots.data?.length === 0 && (
        <p className="text-sm text-neutral-600 dark:text-neutral-300">{t("sources.noRoots")}</p>
      )}
      {roots.data && roots.data.length > 0 && (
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
      )}
    </Dialog>
  );
}
