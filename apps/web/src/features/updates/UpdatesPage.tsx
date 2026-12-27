import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { Download, PackageCheck } from "lucide-react";
import { type ReactNode, useId, useState } from "react";
import { useTranslation } from "react-i18next";

import { Row, RowNote, Rows } from "../../components/Rows";
import { State } from "../../components/State";
import { Switch } from "../../components/Switch";
import { Table } from "../../components/Table";
import { Alert, Button, buttonClass, Card, PageHeader, Select, Spinner } from "../../components/ui";
import { api, type Schemas, unwrap } from "../../lib/api/client";
import { errorMessage } from "../../lib/errors";
import { formatDateTime } from "../../lib/format";
import { Command } from "./Command";
import { FailureText } from "./FailureText";
import { UpgradeDialog } from "./UpgradeDialog";
import {
  isActive,
  UPDATES_KEY,
  type UpdateRun,
  type Updates,
  useUpdates,
  wentBack,
} from "./updates";

type Settings = Schemas["UpdateSettingsIn"];

const HOURS = Array.from({ length: 24 }, (_, hour) => hour);
const TURN_ON = "sudo framevory update-button on";

/** New versions, automatic updates and the last updates of the server. */
export function UpdatesPage() {
  const { t } = useTranslation();
  const updates = useUpdates();
  return (
    <>
      <PageHeader title={t("nav.updates")} intro={t("updates.intro")} />
      {updates.isPending && <Spinner label={t("common.loading")} />}
      {updates.isError && <Alert>{errorMessage(updates.error, t)}</Alert>}
      {updates.data && (
        <div className="space-y-8">
          {updates.data.failure && <AutomaticFailure run={updates.data.failure} />}
          <VersionCard updates={updates.data} />
          <SettingsCard updates={updates.data} />
          <History runs={updates.data.history} />
        </div>
      )}
    </>
  );
}

/** Warning about the automatic update that failed and stopped the next ones. */
function AutomaticFailure({ run }: { run: UpdateRun }) {
  const { t, i18n } = useTranslation();
  return (
    <Alert>
      <strong className="font-semibold">
        {t("updates.failedTitle", {
          version: run.to_version,
          date: formatDateTime(run.finished_at ?? run.created_at, i18n.language),
        })}
      </strong>
      <p>
        <FailureText step={run.step} from={run.from_version} />
      </p>
      <p className="mt-1.5">{t("updates.stoppedHint")}</p>
    </Alert>
  );
}

/** The version in use and the newest version with the button that installs it. */
function VersionCard({ updates }: { updates: Updates }) {
  const { t, i18n } = useTranslation();
  const [confirming, setConfirming] = useState(false);
  const { active, available, button, current_version: current } = updates;
  const runs = t("updates.runs", { version: current });
  if (active) {
    return (
      <VersionBox
        icon={<Download aria-hidden className="size-4.5" />}
        title={t("updates.activeTitle", { version: active.to_version })}
        detail={runs}
      >
        <Link to="/upgrade" className={buttonClass("secondary")}>
          {t("updates.showProgress")}
        </Link>
      </VersionBox>
    );
  }
  if (!available) {
    let detail = t("updates.never");
    if (!updates.check) detail = t("updates.checkOff");
    else if (updates.check_failed) detail = t("updates.checkFailed");
    else if (updates.checked_at) {
      detail = t("updates.checked", { date: formatDateTime(updates.checked_at, i18n.language) });
    }
    return (
      <VersionBox
        icon={<PackageCheck aria-hidden className="size-4.5" />}
        title={t("updates.version", { version: current })}
        detail={detail}
      />
    );
  }
  return (
    <VersionBox
      icon={<Download aria-hidden className="size-4.5" />}
      title={t("updates.available", { version: available.version })}
      detail={runs}
      below={
        !button && (
          <div className="mt-3 border-t border-line pt-3 text-muted">
            {t("updates.byHand")}
            <Command>{`sudo framevory update ${available.version}`}</Command>
          </div>
        )
      }
    >
      {available.page_url && (
        <a
          href={available.page_url}
          target="_blank"
          rel="noreferrer"
          className={buttonClass("ghost")}
        >
          {t("updates.notes")}
        </a>
      )}
      {button && (
        <Button
          onClick={() => {
            setConfirming(true);
          }}
        >
          {t("updates.upgrade")}
        </Button>
      )}
      {confirming && (
        <UpgradeDialog
          updates={updates}
          release={available}
          onClose={() => {
            setConfirming(false);
          }}
        />
      )}
    </VersionBox>
  );
}

/** Framed box with one row about a version. */
function VersionBox(props: {
  icon: ReactNode;
  title: string;
  detail: string;
  below?: ReactNode;
  children?: ReactNode;
}) {
  return (
    <Card flush>
      <Rows>
        <Row {...props} />
      </Rows>
    </Card>
  );
}

/** One setting with its switch. */
function Setting({
  title,
  detail,
  checked,
  disabled,
  onChange,
  children,
}: {
  title: string;
  detail: ReactNode;
  checked: boolean;
  disabled: boolean;
  onChange: (checked: boolean) => void;
  children?: ReactNode;
}) {
  const id = useId();
  return (
    <li className="flex flex-wrap items-center gap-x-6 gap-y-2.5 px-4 py-3.5 text-sm">
      <div className="min-w-56 flex-1">
        <p id={id} className="font-medium text-ink">
          {title}
        </p>
        <div id={`${id}-detail`} className="text-pretty text-muted">
          {detail}
        </div>
      </div>
      <div className="flex items-center gap-3.5">
        {children}
        <Switch
          checked={checked}
          labelledBy={id}
          describedBy={`${id}-detail`}
          disabled={disabled}
          onChange={onChange}
        />
      </div>
    </li>
  );
}

/** The check for new versions and the automatic updates; each change is stored at once. */
function SettingsCard({ updates }: { updates: Updates }) {
  const { t, i18n } = useTranslation();
  const queryClient = useQueryClient();
  const save = useMutation({
    mutationFn: (body: Settings) => unwrap(api.PUT("/api/v1/admin/updates/settings", { body })),
    onSuccess: (stored) => {
      queryClient.setQueryData(UPDATES_KEY, stored);
    },
  });
  const shown: Settings = save.isPending ? save.variables : updates;
  const stopped = updates.failure !== null;
  const localZone = new Intl.DateTimeFormat().resolvedOptions().timeZone;
  const hourFormat = new Intl.DateTimeFormat(i18n.language, {
    timeStyle: "short",
    timeZone: "UTC",
  });

  /** Store one change together with the other settings. */
  function change(part: Partial<Settings>) {
    const { check, automatic, hour, time_zone } = updates;
    save.mutate({ check, automatic, hour, time_zone, ...part });
  }

  let automaticHint: ReactNode = t("updates.automaticHint");
  if (!updates.button) {
    automaticHint = (
      <>
        {t("updates.buttonOff")}
        <Command>{TURN_ON}</Command>
      </>
    );
  } else if (stopped) automaticHint = t("updates.automaticStopped");
  else if (shown.automatic) automaticHint = t("updates.automaticOn", { zone: shown.time_zone });
  return (
    <Card title={t("updates.settings")} flush>
      {save.isError && (
        <div className="p-4 pb-0">
          <Alert>{errorMessage(save.error, t)}</Alert>
        </div>
      )}
      <Rows label={t("updates.settings")}>
        <Setting
          title={t("updates.check")}
          detail={updates.check_locked ? t("updates.checkLocked") : t("updates.checkHint")}
          checked={shown.check}
          disabled={updates.check_locked || save.isPending}
          onChange={(check) => {
            change(check ? { check } : { check, automatic: false });
          }}
        />
        <Setting
          title={t("updates.automatic")}
          detail={automaticHint}
          checked={shown.automatic}
          disabled={save.isPending || (!shown.automatic && (!updates.button || !shown.check))}
          onChange={(automatic) => {
            change(automatic ? { automatic, time_zone: localZone } : { automatic });
          }}
        >
          {shown.automatic && stopped && <State tone="danger">{t("updates.stopped")}</State>}
          {shown.automatic && (
            <Select
              aria-label={t("updates.hour")}
              className="w-auto"
              value={shown.hour}
              disabled={save.isPending}
              onChange={(event) => {
                change({ hour: Number(event.target.value), time_zone: localZone });
              }}
            >
              {HOURS.map((hour) => (
                <option key={hour} value={hour}>
                  {hourFormat.format(Date.UTC(2026, 0, 1, hour))}
                </option>
              ))}
            </Select>
          )}
        </Setting>
      </Rows>
    </Card>
  );
}

/** Result of one update, with the reason of a failure. */
function Result({ run }: { run: UpdateRun }) {
  const { t } = useTranslation();
  if (isActive(run.state)) return <State tone="busy">{t("updates.results.active")}</State>;
  if (run.state === "succeeded") return <State tone="ok">{t("updates.results.succeeded")}</State>;
  return (
    <>
      <State tone="danger">
        {t(wentBack(run) ? "updates.results.wentBack" : "updates.results.failed")}
      </State>
      <span className="mt-1 block text-xs text-muted">{t(`updates.failures.${run.step}`)}</span>
    </>
  );
}

/** The last updates, newest first. */
function History({ runs }: { runs: UpdateRun[] }) {
  const { t, i18n } = useTranslation();
  return (
    <Card title={t("updates.history")} flush>
      {runs.length === 0 ? (
        <RowNote>{t("updates.noHistory")}</RowNote>
      ) : (
        <Table
          caption={t("updates.history")}
          columns={[
            { key: "time", label: t("updates.time") },
            { key: "version", label: t("updates.toVersion") },
            { key: "by", label: t("updates.startedBy") },
            { key: "result", label: t("updates.result") },
          ]}
        >
          {runs.map((run) => (
            <tr key={run.id}>
              <td className="whitespace-nowrap">{formatDateTime(run.created_at, i18n.language)}</td>
              <td className="whitespace-nowrap text-ink">{run.to_version}</td>
              <td>
                {run.trigger === "button"
                  ? (run.started_by ?? "\u2014")
                  : t(`updates.triggers.${run.trigger}`)}
              </td>
              <td className="min-w-44">
                <Result run={run} />
              </td>
            </tr>
          ))}
        </Table>
      )}
    </Card>
  );
}
