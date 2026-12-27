import { useState } from "react";
import { useTranslation } from "react-i18next";

import { Button, Card } from "../../components/ui";
import { ConnectionBadge } from "../org/ConnectionBadge";
import {
  type Connection,
  connectionLabel,
  modeAllows,
  type Provider,
  type Settings,
} from "./aiShared";
import { ConnectionDialog } from "./ConnectionDialog";

interface Editing {
  provider: Provider;
  connection?: Connection;
}

/** Every provider with its state, and a dialog to enter its key or address. */
export function ConnectionsCard({ settings }: { settings: Settings }) {
  const { t } = useTranslation();
  const [editing, setEditing] = useState<Editing | null>(null);
  return (
    <Card title={t("ai.connections")}>
      <p className="text-sm text-neutral-600 dark:text-neutral-300">{t("ai.connectionsHint")}</p>
      <ul className="mt-2 divide-y divide-neutral-200 dark:divide-neutral-800">
        {settings.providers.map((provider) => (
          <ProviderRows
            key={provider.provider}
            settings={settings}
            provider={provider}
            onEdit={setEditing}
          />
        ))}
      </ul>
      {editing && (
        <ConnectionDialog
          {...editing}
          onClose={() => {
            setEditing(null);
          }}
        />
      )}
    </Card>
  );
}

/** The connections of one provider, and a row that adds one when this is possible. */
function ProviderRows({
  settings,
  provider,
  onEdit,
}: {
  settings: Settings;
  provider: Provider;
  onEdit: (editing: Editing) => void;
}) {
  const { t } = useTranslation();
  const service = t(`ai.providers.${provider.provider}`);
  const connections = settings.connections.filter((item) => item.provider === provider.provider);
  const allowed = modeAllows(settings.mode, provider);
  const server = provider.default_base_url === null;
  const canAdd = server || !connections.some((item) => item.id === provider.provider);
  return (
    <>
      {connections.map((connection) => {
        const label = connectionLabel(connection, provider, t);
        return (
          <li key={connection.id} className="flex flex-wrap items-center gap-3 py-3">
            <h3 className="min-w-0 truncate text-sm font-semibold">{label}</h3>
            <ConnectionBadge connected />
            <p className="text-sm text-neutral-500">
              {t(connection.origin === "config" ? "ai.fromConfig" : "ai.fromPage")}
            </p>
            {settings.editable && (
              <Button
                variant="secondary"
                className="ml-auto"
                aria-label={t("ai.editConnection", { provider: label })}
                onClick={() => {
                  onEdit({ provider, connection });
                }}
              >
                {t("common.edit")}
              </Button>
            )}
          </li>
        );
      })}
      {canAdd && (
        <li className="flex flex-wrap items-center gap-3 py-3">
          <h3 className="text-sm font-semibold">
            {connections.length > 0 ? t("ai.anotherServer", { provider: service }) : service}
          </h3>
          {connections.length === 0 && <ConnectionBadge connected={false} />}
          {!allowed && (
            <p className="text-sm text-neutral-500">{t(`ai.modeBlocks.${settings.mode}`)}</p>
          )}
          {settings.editable && (
            <Button
              variant="secondary"
              className="ml-auto"
              disabled={!allowed}
              aria-label={t("ai.newConnection", { provider: service })}
              onClick={() => {
                onEdit({ provider });
              }}
            >
              {t(connections.length > 0 ? "ai.add" : "ai.connect")}
            </Button>
          )}
        </li>
      )}
    </>
  );
}
