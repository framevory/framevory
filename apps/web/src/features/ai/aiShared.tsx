import { useQueryClient } from "@tanstack/react-query";
import type { TFunction } from "i18next";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";

import type { Schemas } from "../../lib/api/client";

export type Settings = Schemas["InstanceAiOut"];
export type Connection = Schemas["ConnectionOut"];
export type Provider = Schemas["ProviderOut"];
export type Task = Schemas["AiTask"];
type Endpoint = Schemas["EndpointOut"];

export const TASKS = ["vision", "embedding", "assistant", "transcription"] as const;

/** One term and its description. */
export function Detail({ term, children }: { term: string; children: ReactNode }) {
  return (
    <div className="flex flex-wrap gap-x-4 sm:grid sm:grid-cols-[11rem_minmax(0,1fr)]">
      <dt className="text-muted">{term}</dt>
      <dd className="wrap-anywhere text-ink">{children}</dd>
    </div>
  );
}

/** Say whether a setting comes from the configuration file or from this page. */
export function Source({ origin }: { origin: Schemas["Origin"] }) {
  const { t } = useTranslation();
  return (
    <Detail term={t("ai.source")}>
      {t(origin === "config" ? "ai.fromConfig" : "ai.fromPage")}
    </Detail>
  );
}

/** Provider with its model below it. */
export function EndpointName({ endpoint }: { endpoint: Endpoint }) {
  const { t } = useTranslation();
  return (
    <p className="w-44 text-ink">
      {t(`ai.providers.${endpoint.provider}`)}
      <span className="block truncate text-xs text-muted" title={endpoint.model}>
        {endpoint.model}
      </span>
    </p>
  );
}

/** Provider, model, address and key state of an endpoint. */
export function EndpointSummary({ endpoint }: { endpoint: Endpoint }) {
  const { t } = useTranslation();
  return (
    <>
      {t(`ai.providers.${endpoint.provider}`)} · {endpoint.model}
      {endpoint.base_url && ` · ${endpoint.base_url}`}
      {endpoint.has_key && ` · ${t("ai.keySet")}`}
    </>
  );
}

/** Return whether the mode of the instance permits a provider. */
export function modeAllows(mode: Settings["mode"], provider: Provider): boolean {
  return mode === "hybrid" || provider.self_hosted === (mode === "local");
}

/** Name a connection; servers also show the name or address that tells them apart. */
export function connectionLabel(connection: Connection, provider: Provider, t: TFunction): string {
  const service = t(`ai.providers.${connection.provider}`);
  if (connection.name) return `${service} · ${connection.name}`;
  return connection.base_url === provider.default_base_url
    ? service
    : `${service} · ${connection.base_url}`;
}

/** Return the connections that can serve a task in the current mode, with their labels. */
export function connectionsFor(settings: Settings, task: Task, t: TFunction) {
  return settings.connections.flatMap((connection) => {
    const provider = settings.providers.find((item) => item.provider === connection.provider);
    if (!provider?.tasks.includes(task) || !modeAllows(settings.mode, provider)) return [];
    return [{ id: connection.id, label: connectionLabel(connection, provider, t) }];
  });
}

/** Show changed settings at once and read the data that depends on them again. */
export function useStoreSettings() {
  const queryClient = useQueryClient();
  return async (settings?: Settings) => {
    if (settings) queryClient.setQueryData(["admin-providers"], settings);
    await Promise.all(
      [...(settings ? [] : ["admin-providers"]), "ai-models", "admin-search", "admin-health"].map(
        (key) => queryClient.invalidateQueries({ queryKey: [key] }),
      ),
    );
  };
}
