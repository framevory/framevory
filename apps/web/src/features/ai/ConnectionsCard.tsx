import { Plus } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { Menu } from "../../components/Menu";
import { Row, RowNote, Rows } from "../../components/Rows";
import { State } from "../../components/State";
import { Button, buttonClass, Card } from "../../components/ui";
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

/** The connected providers, and a menu that adds one. */
export function ConnectionsCard({ settings }: { settings: Settings }) {
  const { t } = useTranslation();
  const [editing, setEditing] = useState<Editing | null>(null);
  const allowed = settings.providers.filter((provider) => modeAllows(settings.mode, provider));
  return (
    <Card
      title={t("ai.connections")}
      hint={t("ai.connectionsHint")}
      actions={
        settings.editable && (
          <Menu
            label={t("ai.addProvider")}
            triggerClass={buttonClass("secondary")}
            trigger={
              <>
                <Plus aria-hidden className="size-4" />
                {t("ai.addProvider")}
              </>
            }
            items={allowed
              .filter((provider) => canAdd(settings, provider))
              .map((provider) => ({
                key: provider.provider,
                label: t(`ai.providers.${provider.provider}`),
                onSelect: () => {
                  setEditing({ provider });
                },
              }))}
          />
        )
      }
      flush
    >
      <Rows label={t("ai.connections")}>
        {settings.connections.map((connection) => (
          <ConnectionRow
            key={connection.id}
            settings={settings}
            connection={connection}
            onEdit={setEditing}
          />
        ))}
      </Rows>
      {settings.connections.length === 0 && <RowNote>{t("ai.noConnections")}</RowNote>}
      {settings.editable && allowed.length < settings.providers.length && (
        <div className="border-t border-line">
          <RowNote>{t(`ai.modeBlocks.${settings.mode}`)}</RowNote>
        </div>
      )}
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

/** Return whether a provider can get one more connection; hosted services have only one. */
function canAdd(settings: Settings, provider: Provider): boolean {
  return (
    provider.default_base_url === null ||
    !settings.connections.some((item) => item.id === provider.provider)
  );
}

/** One connection with its origin and a way to change it. */
function ConnectionRow({
  settings,
  connection,
  onEdit,
}: {
  settings: Settings;
  connection: Connection;
  onEdit: (editing: Editing) => void;
}) {
  const { t } = useTranslation();
  const provider = settings.providers.find((item) => item.provider === connection.provider);
  if (!provider) return null;
  const label = connectionLabel(connection, provider, t);
  return (
    <Row
      title={<h3>{label}</h3>}
      detail={t(connection.origin === "config" ? "ai.fromConfig" : "ai.fromPage")}
    >
      <State tone="ok">{t("sources.connected")}</State>
      {settings.editable && (
        <Button
          variant="secondary"
          aria-label={t("ai.editConnection", { provider: label })}
          onClick={() => {
            onEdit({ provider, connection });
          }}
        >
          {t("common.edit")}
        </Button>
      )}
    </Row>
  );
}
