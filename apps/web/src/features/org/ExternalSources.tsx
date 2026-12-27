import { useMutation, useQuery } from "@tanstack/react-query";
import {
  Activity,
  Cloud,
  Database,
  Folder,
  HardDrive,
  Link2,
  Pause,
  Play,
  Plus,
  RefreshCw,
  SlidersHorizontal,
  Trash2,
} from "lucide-react";
import { type ReactNode, useState } from "react";
import { useTranslation } from "react-i18next";

import { Menu, type MenuItem } from "../../components/Menu";
import { State } from "../../components/State";
import { Alert, Button, Spinner } from "../../components/ui";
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
import { ConnectorAppDialog } from "./ConnectorApp";
import { LocalSourceDialog } from "./LocalSourceDialog";
import { orgPath, useRefresh } from "./sourceShared";

type Source = Schemas["SourceOut"];

const POLL_MS = 5000;
const KINDS = [...CLOUD_KINDS, "local"] as const;

const RECONNECT = "credentials_revoked";

const ICONS = {
  google_drive: HardDrive,
  microsoft: Cloud,
  local: Folder,
  s3: Database,
};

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
    <section className="space-y-3">
      <div>
        <h2 className="text-section text-ink">{t("sources.external")}</h2>
        <p className="mt-0.5 text-sm text-muted">{t("sources.externalHint")}</p>
      </div>
      {sources.isError && <Alert>{errorMessage(sources.error, t)}</Alert>}
      {connectors.isError && <Alert>{errorMessage(connectors.error, t)}</Alert>}
      {action.error && <Alert>{errorMessage(action.error, t)}</Alert>}
      {notice && <Alert tone="success">{notice}</Alert>}
      {sources.isPending && <Spinner label={t("common.loading")} />}
      {sources.data && (
        <ul className="space-y-3">
          {kinds.map((kind) => {
            const connected = ofKind(kind);
            const name = t(`sources.kinds.${kind}`);
            const Icon = ICONS[kind];
            return (
              <li key={kind} className="rounded-xl border border-line text-sm">
                <div className="flex flex-wrap items-center gap-x-3 gap-y-2 p-4">
                  <span className="flex size-9 shrink-0 items-center justify-center rounded-lg bg-hover text-body">
                    <Icon aria-hidden className="size-4.5" />
                  </span>
                  <div className="min-w-0 flex-1">
                    <h3 className="font-medium text-ink">{name}</h3>
                    <p className="text-muted">
                      {connected.length > 0
                        ? t("sources.folderCount", { count: connected.length })
                        : t("sources.disconnected")}
                    </p>
                  </div>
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
                      {connected.length > 0 && <Plus aria-hidden className="size-4" />}
                      {t(connected.length > 0 ? "sources.addFolder" : "sources.connect")}
                    </Button>
                  )}
                  {isInstanceAdmin && kind !== "s3" && kind !== "local" && configured(kind) && (
                    <Menu
                      label={t("sources.actionsFor", { name })}
                      items={[
                        {
                          key: "app",
                          label: t("sources.app.edit"),
                          icon: <SlidersHorizontal aria-hidden className="size-4" />,
                          onSelect: () => {
                            setAppOf(kind);
                          },
                        },
                      ]}
                    />
                  )}
                </div>
                {connected.length > 0 && (
                  <ul aria-label={t("sources.foldersOf", { name })}>
                    {connected.map((source) => (
                      <SourceRow
                        key={source.id}
                        source={source}
                        busy={action.isPending && action.variables.source.id === source.id}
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
    </section>
  );
}

/** State of a source; a lost sign-in is a needed action and not a failure. */
function SourceState({ source, busy }: { source: Source; busy: boolean }) {
  const { t } = useTranslation();
  if (busy) return <State tone="busy">{t("sources.statuses.busy")}</State>;
  if (source.status === "paused") return <State tone="off">{t("sources.statuses.paused")}</State>;
  if (source.last_error_code === RECONNECT) {
    return <State tone="warning">{t("sources.statuses.signIn")}</State>;
  }
  return (
    <State tone={source.status === "error" ? "danger" : "ok"}>
      {t(`sources.statuses.${source.status}`)}
    </State>
  );
}

/** One connected folder or bucket with its state and actions. */
function SourceRow({
  source,
  busy,
  onAction,
}: {
  source: Source;
  busy: boolean;
  onAction: (kind: string) => void;
}) {
  const { t, i18n } = useTranslation();
  const cloud = isCloud(source);
  const facts = [
    cloud && cloudFolder(source),
    source.access === "restricted" && t("sources.restricted"),
    cloud && source.permissions === "upstream" && t("sources.cloud.upstream"),
  ].filter(Boolean);
  const item = (key: string, label: string, icon: ReactNode) => ({
    key,
    label,
    icon,
    onSelect: () => {
      onAction(key);
    },
  });
  const paused = source.status === "paused";
  const items: MenuItem[] = [
    item("sync", t("sources.actions.sync"), <RefreshCw aria-hidden className="size-4" />),
    item("test", t("sources.actions.test"), <Activity aria-hidden className="size-4" />),
    item(
      "pause",
      t(paused ? "sources.actions.resume" : "sources.actions.pause"),
      paused ? <Play aria-hidden className="size-4" /> : <Pause aria-hidden className="size-4" />,
    ),
    ...(cloud
      ? [
          item(
            "reconnect",
            t("sources.actions.reconnect"),
            <Link2 aria-hidden className="size-4" />,
          ),
        ]
      : []),
    {
      key: "delete",
      label: t("sources.actions.delete"),
      icon: <Trash2 aria-hidden className="size-4" />,
      danger: true,
      onSelect: () => {
        if (confirm(t("sources.confirmDelete", { name: source.name }))) onAction("delete");
      },
    },
  ];
  return (
    <li className="flex items-center gap-3 border-t border-line px-4 py-2.5 max-sm:items-start sm:pl-16">
      <div className="flex min-w-0 flex-1 flex-wrap items-center gap-x-3 gap-y-2">
        <div className="min-w-56 flex-1">
          <p className="truncate font-medium text-ink">{source.name}</p>
          {facts.length > 0 && <p className="wrap-anywhere text-muted">{facts.join(" · ")}</p>}
          {source.last_error_code && source.last_error_code !== RECONNECT && (
            <p className="text-muted">
              {t(`errors.${source.last_error_code}`, {
                defaultValue: t("sources.errorCode", { code: source.last_error_code }),
              })}
            </p>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
          {source.last_sync_at && (
            <span className="text-muted">
              {t("sources.lastSync", { time: formatDateTime(source.last_sync_at, i18n.language) })}
            </span>
          )}
          <SourceState source={source} busy={busy} />
          {cloud && source.last_error_code === RECONNECT && (
            <Button
              onClick={() => {
                onAction("reconnect");
              }}
            >
              {t("sources.actions.reconnect")}
            </Button>
          )}
        </div>
      </div>
      <Menu label={t("sources.actionsFor", { name: source.name })} items={items} />
    </li>
  );
}
