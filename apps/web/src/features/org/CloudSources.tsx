import { zodResolver } from "@hookform/resolvers/zod";
import type { TFunction } from "i18next";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useSearch } from "@tanstack/react-router";
import { useForm, useWatch } from "react-hook-form";
import { useTranslation } from "react-i18next";
import { z } from "zod";

import { Dialog } from "../../components/Dialog";
import { Alert, Button, Card, Field, Input, Select } from "../../components/ui";
import { api, unwrap, type Schemas } from "../../lib/api/client";
import { errorMessage } from "../../lib/errors";
import { useSession } from "../../lib/session";
import { ConnectorAppSettings } from "./ConnectorApp";
import { AccessFields, orgPath } from "./sourceShared";

type Source = Schemas["SourceOut"];
type Group = Schemas["GroupOut"];
type SourcePrincipal = Schemas["SourcePrincipalOut"];

export const CLOUD_KINDS = ["google_drive", "microsoft"] as const;

/** Error of a source whose account must give access again. */
export const RECONNECT = "credentials_revoked";

const cloudSchema = z.object({
  name: z.string().trim().min(1).max(200),
  folder_url: z.string().trim().min(1).max(2048),
  permissions: z.enum(["upstream", "source"]),
  access: z.enum(["organization", "restricted"]),
  group_ids: z.array(z.string()),
});

type CloudValues = z.infer<typeof cloudSchema>;
export type CloudKind = (typeof CLOUD_KINDS)[number];

/** Tell whether a source reads a cloud drive. */
export function isCloud(source: Source) {
  return (CLOUD_KINDS as readonly string[]).includes(source.kind);
}

/** Return the connected account and folder of a cloud source. */
export function cloudFolder(source: Source) {
  const { account, root_name: folder } = source.settings;
  return typeof account === "string" && typeof folder === "string"
    ? `${account} · ${folder}`
    : undefined;
}

/** Ask for a new sign-in of a cloud source; the answer has the address of the provider. */
export function startReconnect(orgId: string, sourceId: string) {
  return unwrap(
    api.POST("/api/v1/orgs/{org_id}/sources/{source_id}/reconnect", {
      params: { path: { org_id: orgId, source_id: sourceId } },
    }),
  );
}

/** Send the browser to the provider page where the admin grants read access. */
export function openConsent(started: Schemas["AuthorizeOut"]) {
  globalThis.location.assign(started.authorize_url);
}

/** Result of a connection, read from the address the provider returned to. */
export function ConnectResult() {
  const { t } = useTranslation();
  const search = useSearch({ from: "/org-admin/$orgSlug/sources" });
  if (search.connected) return <Alert tone="success">{t("sources.cloud.connected")}</Alert>;
  if (search.connect_error) {
    return (
      <Alert>
        {t(`errors.${search.connect_error}`, { defaultValue: t("errors.connect_failed") })}
      </Alert>
    );
  }
  return null;
}

/** Dialog that connects a folder of a cloud service; a missing app comes first. */
export function CloudSourceDialog({
  orgId,
  provider,
  configured,
  onClose,
}: {
  orgId: string;
  provider: CloudKind;
  configured: boolean;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const isInstanceAdmin = useSession().data?.is_instance_admin ?? false;
  const service = t(`sources.kinds.${provider}`);
  return (
    <Dialog title={t("sources.cloud.add", { service })} onClose={onClose}>
      {configured && <CloudSourceForm orgId={orgId} provider={provider} />}
      {!configured && isInstanceAdmin && <ConnectorAppSettings provider={provider} />}
      {!configured && !isInstanceAdmin && (
        <p className="text-sm text-muted">{t("sources.cloud.noApp", { service })}</p>
      )}
    </Dialog>
  );
}

/** Folder, access and permissions of a new cloud source. */
function CloudSourceForm({ orgId, provider }: { orgId: string; provider: CloudKind }) {
  const { t } = useTranslation();
  const form = useForm<CloudValues>({
    resolver: zodResolver(cloudSchema),
    defaultValues: {
      name: "",
      folder_url: "",
      permissions: "upstream",
      access: "organization",
      group_ids: [],
    },
  });
  const connect = useMutation({
    mutationFn: (values: CloudValues) =>
      unwrap(
        api.POST("/api/v1/orgs/{org_id}/sources/connect", {
          ...orgPath(orgId),
          body: { provider, ...values },
        }),
      ),
    onSuccess: openConsent,
  });
  const access = useWatch({ control: form.control, name: "access" });
  const errors = form.formState.errors;
  return (
    <form
      noValidate
      className="grid gap-4 sm:grid-cols-2"
      onSubmit={(event) =>
        void form.handleSubmit((values) => {
          connect.mutate(values);
        })(event)
      }
    >
      {connect.error && (
        <div className="sm:col-span-2">
          <Alert>{errorMessage(connect.error, t)}</Alert>
        </div>
      )}
      <Field label={t("sources.name")} error={errors.name && t("validation.required")}>
        {(id, describedBy) => (
          <Input id={id} aria-describedby={describedBy} {...form.register("name")} />
        )}
      </Field>
      <Field
        label={t("sources.cloud.folder")}
        hint={t(`sources.cloud.folderHint.${provider}`)}
        error={errors.folder_url && t("validation.required")}
      >
        {(id, describedBy) => (
          <Input
            id={id}
            type="url"
            autoComplete="off"
            aria-describedby={describedBy}
            {...form.register("folder_url")}
          />
        )}
      </Field>
      <Field label={t("sources.cloud.permissions")} hint={t("sources.cloud.permissionsHint")}>
        {(id, describedBy) => (
          <Select id={id} aria-describedby={describedBy} {...form.register("permissions")}>
            <option value="upstream">{t("sources.cloud.upstream")}</option>
            <option value="source">{t("sources.cloud.sourceOnly")}</option>
          </Select>
        )}
      </Field>
      <AccessFields
        orgId={orgId}
        access={access}
        accessField={form.register("access")}
        groupField={form.register("group_ids")}
      />
      <div className="sm:col-span-2">
        <Button type="submit" busy={connect.isPending}>
          {t("sources.cloud.connect")}
        </Button>
      </div>
    </form>
  );
}

/** Upstream groups and domains of cloud sources, mapped to Framevory groups. */
export function UpstreamGroups({ orgId }: { orgId: string }) {
  const { t } = useTranslation();
  const sources = useQuery({
    queryKey: ["sources", orgId],
    queryFn: () => unwrap(api.GET("/api/v1/orgs/{org_id}/sources", orgPath(orgId))),
  });
  const groups = useQuery({
    queryKey: ["groups", orgId],
    queryFn: () => unwrap(api.GET("/api/v1/orgs/{org_id}/groups", orgPath(orgId))),
  });
  const upstream = sources.data?.filter(
    (source) => isCloud(source) && source.permissions === "upstream",
  );
  if (!upstream?.length) return null;
  return (
    <Card title={t("sources.cloud.upstreamGroups")}>
      <p className="mb-4 text-sm text-muted">{t("sources.cloud.upstreamGroupsHint")}</p>
      <div className="space-y-6">
        {upstream.map((source) => (
          <SourcePrincipals
            key={source.id}
            orgId={orgId}
            source={source}
            groups={groups.data ?? []}
          />
        ))}
      </div>
    </Card>
  );
}

/** Return a readable label of a principal. */
function principalLabel(principal: string, t: TFunction) {
  if (principal.startsWith("domain:")) {
    return t("sources.cloud.domain", { name: principal.slice("domain:".length) });
  }
  const name = principal.split(":").slice(2).join(":");
  return t("sources.cloud.group", { name });
}

/** Principals of one source with a group checkbox for each Framevory group. */
function SourcePrincipals({
  orgId,
  source,
  groups,
}: {
  orgId: string;
  source: Source;
  groups: Group[];
}) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const queryKey = ["source-principals", orgId, source.id];
  const principals = useQuery({
    queryKey,
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/orgs/{org_id}/sources/{source_id}/principals", {
          params: { path: { org_id: orgId, source_id: source.id } },
        }),
      ),
  });
  const toggle = useMutation({
    mutationFn: async ({ row, group }: { row: SourcePrincipal; group: Group }) => {
      const path = { params: { path: { org_id: orgId, group_id: group.id } } };
      const current = await unwrap(
        api.GET("/api/v1/orgs/{org_id}/groups/{group_id}/principals", path),
      );
      const mapped = row.group_ids.includes(group.id);
      const next = mapped
        ? current.principals.filter((principal) => principal !== row.principal)
        : [...current.principals, row.principal];
      await unwrap(
        api.PUT("/api/v1/orgs/{org_id}/groups/{group_id}/principals", {
          ...path,
          body: { principals: next },
        }),
      );
    },
    onSettled: async () => {
      await queryClient.invalidateQueries({ queryKey });
      await queryClient.invalidateQueries({ queryKey: ["assets", orgId] });
    },
  });
  return (
    <section aria-label={source.name}>
      <h3 className="text-sm font-medium text-ink">{source.name}</h3>
      {toggle.error && <Alert>{errorMessage(toggle.error, t)}</Alert>}
      {principals.data?.length === 0 && (
        <p className="text-sm text-muted">{t("sources.cloud.noUpstreamGroups")}</p>
      )}
      <ul className="divide-y divide-line">
        {principals.data?.map((row) => (
          <li key={row.principal} className="flex flex-wrap items-center gap-3 py-2 text-sm">
            <span className="min-w-0 flex-1 truncate">
              {principalLabel(row.principal, t)}
              <span className="text-muted">
                {" · "}
                {t("sources.cloud.files", { count: row.files })}
              </span>
            </span>
            {groups.length === 0 && (
              <span className="text-muted">{t("sources.cloud.noGroups")}</span>
            )}
            {groups.map((group) => (
              <label key={group.id} className="flex items-center gap-1">
                <input
                  type="checkbox"
                  aria-label={t("sources.cloud.mapTo", {
                    principal: principalLabel(row.principal, t),
                    group: group.name,
                  })}
                  checked={row.group_ids.includes(group.id)}
                  disabled={toggle.isPending}
                  onChange={() => {
                    toggle.mutate({ row, group });
                  }}
                />
                {group.name}
              </label>
            ))}
          </li>
        ))}
      </ul>
    </section>
  );
}
