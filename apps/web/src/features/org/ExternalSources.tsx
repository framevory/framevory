import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { Alert, Button, Card, Spinner } from "../../components/ui";
import { api, type Schemas, unwrap } from "../../lib/api/client";
import { errorMessage } from "../../lib/errors";
import { formatDateTime } from "../../lib/format";
import { useSession } from "../../lib/session";
import {
  CLOUD_KINDS,
  type CloudKind,
  cloudFolder,
  CloudSourceDialog,
  isCloud,
  openConsent,
} from "./CloudSources";
import { ConnectionBadge } from "./ConnectionBadge";
import { ConnectorAppDialog } from "./ConnectorApp";
import { LocalSourceDialog } from "./LocalSourceDialog";
import { orgPath, useRefresh } from "./sourceShared";

type Source = Schemas["SourceOut"];

const POLL_MS = 5000;
const KINDS = [...CLOUD_KINDS, "local"] as const;

/** Return the actions of a source; cloud sources can be reconnected. */
function actions(source: Source) {
  const base = ["sync", "test", "pause", "delete"] as const;
  return isCloud(source) ? (["reconnect", ...base] as const) : base;
}

/** Every kind of external source with its state, its folders and a way to connect one. */
export function ExternalSources({ orgId }: { orgId: string }) {
  const { t } = useTranslation();
  const refresh = useRefresh(orgId);
  const [notice, setNotice] = useState<string>();
  const [adding, setAdding] = useState<(typeof KINDS)[number]>();
  const [appOf, setAppOf] = useState<CloudKind>();
  const isInstanceAdmin = useSession().data?.is_instance_admin ?? false;
  const sources = useQuery({
    queryKey: ["sources", orgId],
    queryFn: () => unwrap(api.GET("/api/v1/orgs/{org_id}/sources", orgPath(orgId))),
    refetchInterval: POLL_MS,
  });
  const connectors = useQuery({
    queryKey: ["connectors", orgId],
    queryFn: () => unwrap(api.GET("/api/v1/orgs/{org_id}/connectors", orgPath(orgId))),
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
      } else if (kind === "reconnect") {
        openConsent(
          await unwrap(
            api.POST("/api/v1/orgs/{org_id}/sources/{source_id}/reconnect", sourcePath(source)),
          ),
        );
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

  const ofKind = (kind: Source["kind"]) =>
    sources.data?.filter((source) => source.kind === kind) ?? [];
  const configured = (kind: CloudKind) =>
    connectors.data?.some((item) => item.provider === kind && item.configured) ?? false;
  const kinds = ofKind("s3").length > 0 ? [...KINDS, "s3" as const] : KINDS;
  const close = () => {
    setAdding(undefined);
  };

  return (
    <Card title={t("sources.external")}>
      <p className="mb-4 text-sm text-neutral-600 dark:text-neutral-300">
        {t("sources.externalHint")}
      </p>
      {sources.isError && <Alert>{errorMessage(sources.error, t)}</Alert>}
      {connectors.isError && <Alert>{errorMessage(connectors.error, t)}</Alert>}
      {action.error && <Alert>{errorMessage(action.error, t)}</Alert>}
      {notice && <Alert tone="success">{notice}</Alert>}
      {sources.isPending && <Spinner label={t("common.loading")} />}
      {sources.data && (
        <ul className="divide-y divide-neutral-200 dark:divide-neutral-800">
          {kinds.map((kind) => {
            const connected = ofKind(kind);
            const name = t(`sources.kinds.${kind}`);
            return (
              <li key={kind} className="space-y-3 py-4">
                <div className="flex flex-wrap items-center gap-3">
                  <h3 className="text-sm font-semibold">{name}</h3>
                  <ConnectionBadge connected={connected.length > 0} />
                  <span className="ml-auto" />
                  {isInstanceAdmin && kind !== "s3" && kind !== "local" && configured(kind) && (
                    <Button
                      variant="secondary"
                      aria-label={t("sources.app.editOf", { name })}
                      onClick={() => {
                        setAppOf(kind);
                      }}
                    >
                      {t("sources.app.edit")}
                    </Button>
                  )}
                  {kind !== "s3" && (
                    <Button
                      variant="secondary"
                      disabled={kind !== "local" && connectors.isPending}
                      aria-label={t(
                        connected.length > 0 ? "sources.addFolderTo" : "sources.connectTo",
                        { name },
                      )}
                      onClick={() => {
                        setAdding(kind);
                      }}
                    >
                      {t(connected.length > 0 ? "sources.addFolder" : "sources.connect")}
                    </Button>
                  )}
                </div>
                {connected.length > 0 && (
                  <ul className="divide-y divide-neutral-200 rounded-md px-4 ring-1 ring-neutral-200 dark:divide-neutral-800 dark:ring-neutral-800">
                    {connected.map((source) => (
                      <SourceRow
                        key={source.id}
                        source={source}
                        busy={
                          action.isPending && action.variables.source.id === source.id
                            ? action.variables.kind
                            : undefined
                        }
                        onAction={(choice) => {
                          action.mutate({ kind: choice, source });
                        }}
                      />
                    ))}
                  </ul>
                )}
              </li>
            );
          })}
        </ul>
      )}
      {adding === "local" && <LocalSourceDialog orgId={orgId} onClose={close} />}
      {adding && adding !== "local" && (
        <CloudSourceDialog
          orgId={orgId}
          provider={adding}
          configured={configured(adding)}
          onClose={close}
        />
      )}
      {appOf && (
        <ConnectorAppDialog
          provider={appOf}
          onClose={() => {
            setAppOf(undefined);
          }}
        />
      )}
    </Card>
  );
}

/** One connected folder or bucket with its state and actions. */
function SourceRow({
  source,
  busy,
  onAction,
}: {
  source: Source;
  busy?: string;
  onAction: (kind: string) => void;
}) {
  const { t, i18n } = useTranslation();
  return (
    <li className="flex flex-wrap items-center gap-3 py-3">
      <div className="min-w-0 flex-1">
        <p className="truncate text-sm font-medium">{source.name}</p>
        {isCloud(source) && (
          <p className="truncate text-sm text-neutral-500">{cloudFolder(source)}</p>
        )}
        <p className="text-sm text-neutral-500">
          {t(`sources.statuses.${source.status}`)}
          {source.access === "restricted" && ` · ${t("sources.restricted")}`}
          {isCloud(source) &&
            source.permissions === "upstream" &&
            ` · ${t("sources.cloud.upstream")}`}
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
      <div className="flex flex-wrap gap-2">
        {actions(source).map((kind) => (
          <Button
            key={kind}
            variant={kind === "delete" ? "danger" : "secondary"}
            busy={busy === kind}
            onClick={() => {
              if (kind !== "delete" || confirm(t("sources.confirmDelete", { name: source.name }))) {
                onAction(kind);
              }
            }}
          >
            {kind === "pause" && source.status === "paused"
              ? t("sources.actions.resume")
              : t(`sources.actions.${kind}`)}
          </Button>
        ))}
      </div>
    </li>
  );
}
