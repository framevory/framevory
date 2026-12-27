import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { Dialog } from "../../components/Dialog";
import { Alert, Button, Field, Select, Textarea } from "../../components/ui";
import { api, unwrap } from "../../lib/api/client";
import { errorMessage } from "../../lib/errors";
import { modeAllows, type Settings, useStoreSettings } from "./aiShared";

const MODES = ["external", "hybrid", "local"] as const;

/** Dialog for the mode and for what organizations may choose. */
export function PolicyDialog({ settings, onClose }: { settings: Settings; onClose: () => void }) {
  const { t } = useTranslation();
  return (
    <Dialog title={t("ai.editPolicy")} onClose={onClose}>
      <PolicyForm settings={settings} onDone={onClose} />
    </Dialog>
  );
}

/** Mode, organization providers and the addresses that organizations may use. */
function PolicyForm({ settings, onDone }: { settings: Settings; onDone: () => void }) {
  const { t } = useTranslation();
  const store = useStoreSettings();
  const [mode, setMode] = useState(settings.mode);
  const [overrides, setOverrides] = useState(settings.allow_org_overrides);
  const [chosen, setChosen] = useState(settings.org_providers);
  const [addresses, setAddresses] = useState(settings.org_endpoints.join("\n"));
  const offered = settings.providers.filter((provider) => modeAllows(mode, provider));
  const save = useMutation({
    mutationFn: () =>
      unwrap(
        api.PUT("/api/v1/admin/providers/policy", {
          body: {
            mode,
            allow_org_overrides: overrides,
            org_providers: offered
              .map((provider) => provider.provider)
              .filter((name) => chosen.includes(name)),
            org_endpoints: addresses.split(/\s+/).filter(Boolean),
          },
        }),
      ),
    onSuccess: async (changed) => {
      onDone();
      await store(changed);
    },
  });
  const remove = useMutation({
    mutationFn: () => unwrap(api.DELETE("/api/v1/admin/providers/policy")),
    onSuccess: async () => {
      onDone();
      await store();
    },
  });
  const error = save.error ?? remove.error;
  return (
    <form
      noValidate
      className="space-y-4"
      onSubmit={(event) => {
        event.preventDefault();
        save.mutate();
      }}
    >
      {error && <Alert>{errorMessage(error, t)}</Alert>}
      <Field label={t("ai.mode")} hint={t("ai.modeHint")}>
        {(id, describedBy) => (
          <Select
            id={id}
            aria-describedby={describedBy}
            value={mode}
            onChange={(event) => {
              const next = MODES.find((item) => item === event.target.value);
              if (next) setMode(next);
            }}
          >
            {MODES.map((item) => (
              <option key={item} value={item}>
                {t(`ai.modes.${item}`)}
              </option>
            ))}
          </Select>
        )}
      </Field>
      <label className="flex items-start gap-2 text-sm">
        <input
          type="checkbox"
          className="mt-0.5"
          checked={overrides}
          onChange={(event) => {
            setOverrides(event.target.checked);
          }}
        />
        <span>
          {t("ai.allowOverrides")}
          <span className="block text-neutral-500">{t("ai.allowOverridesHint")}</span>
        </span>
      </label>
      {overrides && (
        <>
          <fieldset className="grid gap-2 sm:grid-cols-2">
            <legend className="mb-2 text-sm font-medium">{t("ai.orgOverrides")}</legend>
            {offered.map(({ provider }) => (
              <label key={provider} className="flex items-center gap-2 text-sm">
                <input
                  type="checkbox"
                  checked={chosen.includes(provider)}
                  onChange={(event) => {
                    setChosen(
                      event.target.checked
                        ? [...chosen, provider]
                        : chosen.filter((name) => name !== provider),
                    );
                  }}
                />
                {t(`ai.providers.${provider}`)}
              </label>
            ))}
          </fieldset>
          <Field label={t("ai.approvedEndpoints")} hint={t("ai.approvedEndpointsHint")}>
            {(id, describedBy) => (
              <Textarea
                id={id}
                rows={3}
                aria-describedby={describedBy}
                value={addresses}
                onChange={(event) => {
                  setAddresses(event.target.value);
                }}
              />
            )}
          </Field>
        </>
      )}
      <div className="flex flex-wrap gap-2">
        <Button type="submit" busy={save.isPending}>
          {t("common.save")}
        </Button>
        {settings.policy_origin === "database" && (
          <Button
            variant="danger"
            busy={remove.isPending}
            onClick={() => {
              if (confirm(t("ai.confirmPolicyConfig"))) remove.mutate();
            }}
          >
            {t("ai.useConfig")}
          </Button>
        )}
      </div>
    </form>
  );
}
