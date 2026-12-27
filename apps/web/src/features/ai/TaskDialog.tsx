import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { Dialog } from "../../components/Dialog";
import { Alert, Button, Field, Input, Select } from "../../components/ui";
import { api, type Schemas, unwrap } from "../../lib/api/client";
import { errorMessage } from "../../lib/errors";
import { connectionsFor, type Settings, type Task, useStoreSettings } from "./aiShared";
import { ModelField } from "./ModelField";

type ModelRef = Schemas["ModelRefIn"];
type Endpoint = Schemas["InstanceEndpointOut"];
type Option = ReturnType<typeof connectionsFor>[number];

const MODELS_STALE_MS = 60_000;
const NO_PRICES = {
  currency: "USD",
  input_per_million_tokens: "",
  output_per_million_tokens: "",
};
const CURRENCY = /^[A-Z]{3}$/;
const PRICE = /^\d{1,6}(\.\d{1,6})?$/;

/** Dialog that selects the provider and the model of a task. */
export function TaskDialog({
  settings,
  task,
  onClose,
}: {
  settings: Settings;
  task: Task;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const options = connectionsFor(settings, task, t);
  const current = settings.tasks.some((item) => item.task === task);
  return (
    <Dialog
      title={t(current ? "ai.changeTask" : "ai.setUpTask", { task: t(`ai.tasks.${task}`) })}
      onClose={onClose}
    >
      {options.length > 0 ? (
        <TaskForm settings={settings} task={task} options={options} onDone={onClose} />
      ) : (
        <p className="text-sm">{t("ai.connectFirst")}</p>
      )}
    </Dialog>
  );
}

/** Return the model in use, or the first connection when there is none. */
function initialChoice(options: Option[], endpoint?: Endpoint | null): ModelRef {
  if (endpoint && options.some((option) => option.id === endpoint.connection_id)) {
    return { connection_id: endpoint.connection_id, model: endpoint.model };
  }
  return { connection_id: options[0]?.id ?? "", model: "" };
}

/** Provider, model, optional fallback and optional prices of a task. */
function TaskForm({
  settings,
  task,
  options,
  onDone,
}: {
  settings: Settings;
  task: Task;
  options: Option[];
  onDone: () => void;
}) {
  const { t } = useTranslation();
  const store = useStoreSettings();
  const current = settings.tasks.find((item) => item.task === task);
  const path = { params: { path: { task } } };
  const [primary, setPrimary] = useState(initialChoice(options, current?.endpoint));
  const [fallback, setFallback] = useState(
    current?.fallback ? initialChoice(options, current.fallback) : null,
  );
  const [prices, setPrices] = useState(current?.pricing ?? null);
  const [checked, setChecked] = useState(false);
  const complete =
    primary.model.trim() !== "" &&
    fallback?.model.trim() !== "" &&
    (prices === null ||
      (CURRENCY.test(prices.currency) &&
        PRICE.test(prices.input_per_million_tokens) &&
        PRICE.test(prices.output_per_million_tokens)));
  const save = useMutation({
    mutationFn: () =>
      unwrap(
        api.PUT("/api/v1/admin/providers/tasks/{task}", {
          ...path,
          body: {
            connection_id: primary.connection_id,
            model: primary.model.trim(),
            fallback: fallback && { ...fallback, model: fallback.model.trim() },
            pricing: prices,
          },
        }),
      ),
    onSuccess: async (changed) => {
      onDone();
      await store(changed);
    },
  });
  const remove = useMutation({
    mutationFn: () => unwrap(api.DELETE("/api/v1/admin/providers/tasks/{task}", path)),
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
        setChecked(true);
        if (complete) save.mutate();
      }}
    >
      {error && <Alert>{errorMessage(error, t)}</Alert>}
      <ModelPicker
        task={task}
        options={options}
        value={primary}
        onChange={setPrimary}
        providerLabel={t("ai.provider")}
        modelLabel={t("ai.model")}
        checked={checked}
      />
      <label className="flex items-start gap-2 text-sm">
        <input
          type="checkbox"
          className="mt-0.5"
          checked={fallback !== null}
          onChange={(event) => {
            setFallback(event.target.checked ? initialChoice(options) : null);
          }}
        />
        <span>
          {t("ai.useFallback")}
          <span className="block text-muted">{t("ai.useFallbackHint")}</span>
        </span>
      </label>
      {fallback && (
        <ModelPicker
          task={task}
          options={options}
          value={fallback}
          onChange={setFallback}
          providerLabel={t("ai.fallbackProvider")}
          modelLabel={t("ai.fallbackModel")}
          checked={checked}
        />
      )}
      <label className="flex items-start gap-2 text-sm">
        <input
          type="checkbox"
          className="mt-0.5"
          checked={prices !== null}
          onChange={(event) => {
            setPrices(event.target.checked ? NO_PRICES : null);
          }}
        />
        <span>
          {t("ai.estimateCosts")}
          <span className="block text-muted">{t("ai.estimateCostsHint")}</span>
        </span>
      </label>
      {prices && <PriceFields prices={prices} onChange={setPrices} checked={checked} />}
      <div className="flex flex-wrap items-center gap-2">
        <Button type="submit" busy={save.isPending}>
          {t("ai.testAndSave")}
        </Button>
        {current?.origin === "database" && (
          <Button
            variant="danger"
            busy={remove.isPending}
            onClick={() => {
              if (confirm(t("ai.confirmRemoveTask"))) remove.mutate();
            }}
          >
            {t("common.remove")}
          </Button>
        )}
        {save.isPending && (
          <p role="status" className="text-sm text-muted">
            {t("ai.testing")}
          </p>
        )}
      </div>
    </form>
  );
}

/** Connection and model; the models come from the provider when the connection changes. */
function ModelPicker({
  task,
  options,
  value,
  onChange,
  providerLabel,
  modelLabel,
  checked,
}: {
  task: Task;
  options: Option[];
  value: ModelRef;
  onChange: (value: ModelRef) => void;
  providerLabel: string;
  modelLabel: string;
  checked: boolean;
}) {
  const { t } = useTranslation();
  const connectionId = value.connection_id;
  const models = useQuery({
    queryKey: ["ai-models", connectionId, task],
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/admin/providers/connections/{connection_id}/models", {
          params: { path: { connection_id: connectionId }, query: { task } },
        }),
      ),
    staleTime: MODELS_STALE_MS,
    retry: false,
  });
  return (
    <>
      <Field label={providerLabel}>
        {(id) => (
          <Select
            id={id}
            value={connectionId}
            onChange={(event) => {
              onChange({ connection_id: event.target.value, model: "" });
            }}
          >
            {options.map((option) => (
              <option key={option.id} value={option.id}>
                {option.label}
              </option>
            ))}
          </Select>
        )}
      </Field>
      <ModelField
        key={connectionId}
        label={modelLabel}
        value={value.model}
        onChange={(model) => {
          onChange({ connection_id: connectionId, model });
        }}
        models={models.data?.models}
        loading={models.isPending}
        failure={models.error ? errorMessage(models.error, t) : undefined}
        error={checked && !value.model.trim() ? t("validation.required") : undefined}
      />
    </>
  );
}

/** Currency and prices of a model. */
function PriceFields({
  prices,
  onChange,
  checked,
}: {
  prices: Schemas["PricingOut"];
  onChange: (prices: Schemas["PricingOut"]) => void;
  checked: boolean;
}) {
  const { t } = useTranslation();
  const fields = [
    { name: "currency", pattern: CURRENCY, error: "ai.currencyInvalid" },
    { name: "input_per_million_tokens", pattern: PRICE, error: "ai.priceInvalid" },
    { name: "output_per_million_tokens", pattern: PRICE, error: "ai.priceInvalid" },
  ] as const;
  return (
    <div className="grid gap-4 sm:grid-cols-3">
      {fields.map(({ name, pattern, error }) => (
        <Field
          key={name}
          label={t(`ai.prices.${name}`)}
          error={checked && !pattern.test(prices[name]) ? t(error) : undefined}
        >
          {(id, describedBy) => (
            <Input
              id={id}
              autoComplete="off"
              inputMode={name === "currency" ? "text" : "decimal"}
              aria-describedby={describedBy}
              value={prices[name]}
              onChange={(event) => {
                onChange({ ...prices, [name]: event.target.value.trim() });
              }}
            />
          )}
        </Field>
      ))}
    </div>
  );
}
