import { useQuery, useQueryClient } from "@tanstack/react-query";
import type { UseFormRegisterReturn } from "react-hook-form";
import { useTranslation } from "react-i18next";

import { Field, Select } from "../../components/ui";
import { api, unwrap, type Schemas } from "../../lib/api/client";

type Access = Schemas["SourceAccess"];

/** Return the path parameters of an organization. */
export function orgPath(orgId: string) {
  return { params: { path: { org_id: orgId } } };
}

/** Refresh sources, upload storage, jobs and assets after a change. */
export function useRefresh(orgId: string) {
  const queryClient = useQueryClient();
  return async () => {
    await Promise.all(
      ["sources", "upload-storage", "jobs", "assets"].map((key) =>
        queryClient.invalidateQueries({ queryKey: [key, orgId] }),
      ),
    );
  };
}

/** Access level and groups of a new source. */
export function AccessFields({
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
