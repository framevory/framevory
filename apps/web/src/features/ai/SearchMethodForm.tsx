import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Minus, Plus } from "lucide-react";
import { useId, useState } from "react";
import { useTranslation } from "react-i18next";

import { Alert, Button, Field, Input } from "../../components/ui";
import { api, unwrap } from "../../lib/api/client";
import { errorMessage } from "../../lib/errors";
import type { Settings } from "./aiShared";
import {
  activeMethod,
  MAX_FILES,
  METHODS,
  MIN_FILES,
  missesFiles,
  SEARCH_KEY,
  type SearchMethod,
  type SearchSettings,
  TOKENS_PER_FILE,
} from "./searchMethods";
import { TooLargeWarning } from "./TooLargeWarning";

type Option = (typeof METHODS)[number];

/** The methods with their pros and cons, and the number of files that the AI model compares. */
export function SearchMethodForm({
  search,
  settings,
}: {
  search: SearchSettings;
  settings: Settings;
}) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const [method, setMethod] = useState(search.method);
  const [entered, setEntered] = useState(String(search.compared_files));
  const files = Number(entered);
  const valid = Number.isInteger(files) && files >= MIN_FILES && files <= MAX_FILES;
  const comparing = method !== "embeddings";
  const active = activeMethod(search, method);

  const changed = method !== search.method || entered !== String(search.compared_files);

  /** Show the stored settings again. */
  function reset(stored: SearchSettings) {
    setMethod(stored.method);
    setEntered(String(stored.compared_files));
  }

  /** Use the changed settings everywhere. */
  async function finish(stored?: SearchSettings) {
    if (stored) queryClient.setQueryData(SEARCH_KEY, stored);
    else {
      await queryClient.invalidateQueries({ queryKey: SEARCH_KEY });
      stored = queryClient.getQueryData<SearchSettings>(SEARCH_KEY);
    }
    if (stored) reset(stored);
    await queryClient.invalidateQueries({ queryKey: ["search-features"] });
  }

  const save = useMutation({
    mutationFn: () =>
      unwrap(
        api.PUT("/api/v1/admin/search", {
          body: { method, compared_files: valid ? files : search.compared_files },
        }),
      ),
    onSuccess: finish,
  });
  const remove = useMutation({
    mutationFn: () => unwrap(api.DELETE("/api/v1/admin/search")),
    onSuccess: () => finish(),
  });
  const error = save.error ?? remove.error;
  return (
    <form
      noValidate
      className="space-y-4"
      onSubmit={(event) => {
        event.preventDefault();
        if (valid || !comparing) save.mutate();
      }}
    >
      {error && <Alert>{errorMessage(error, t)}</Alert>}
      <fieldset>
        <legend className="sr-only">{t("ai.search.choose")}</legend>
        <div className="grid gap-3 md:grid-cols-3">
          {METHODS.map((option) => (
            <MethodOption
              key={option.method}
              option={option}
              search={search}
              checked={method === option.method}
              onSelect={setMethod}
            />
          ))}
        </div>
      </fieldset>
      {active !== method && active !== "combined" && (
        <Alert tone="info">{t(`ai.search.active.${active}`)}</Alert>
      )}
      {comparing && (
        <>
          <div className="rounded-xl border border-line p-4">
            <Field
              label={t("ai.search.filesLabel")}
              hint={t("ai.search.filesHint", { min: MIN_FILES, max: MAX_FILES })}
              error={
                valid ? undefined : t("ai.search.filesInvalid", { min: MIN_FILES, max: MAX_FILES })
              }
            >
              {(id, describedBy) => (
                <Input
                  id={id}
                  type="number"
                  className="max-w-32"
                  min={MIN_FILES}
                  max={MAX_FILES}
                  aria-describedby={describedBy}
                  aria-invalid={!valid}
                  value={entered}
                  onChange={(event) => {
                    setEntered(event.target.value);
                  }}
                />
              )}
            </Field>
            {valid && <SearchCost settings={settings} files={files} />}
          </div>
          {valid && missesFiles(search, method, files) && (
            <TooLargeWarning search={search} files={files} />
          )}
        </>
      )}
      {(changed || search.origin === "database") && (
        <div className="flex flex-wrap items-center gap-2">
          {changed && (
            <>
              <Button type="submit" busy={save.isPending}>
                {t("ai.search.save")}
              </Button>
              <Button
                variant="ghost"
                onClick={() => {
                  reset(search);
                }}
              >
                {t("common.cancel")}
              </Button>
            </>
          )}
          {!changed && (
            <Button
              variant="ghost"
              className="-ml-3.5"
              busy={remove.isPending}
              onClick={() => {
                if (confirm(t("ai.search.confirmConfig"))) remove.mutate();
              }}
            >
              {t("ai.useConfig")}
            </Button>
          )}
        </div>
      )}
    </form>
  );
}

/** One method with its pros and cons; it is off while the model that it needs is missing. */
function MethodOption({
  option,
  search,
  checked,
  onSelect,
}: {
  option: Option;
  search: SearchSettings;
  checked: boolean;
  onSelect: (method: SearchMethod) => void;
}) {
  const { t } = useTranslation();
  const hintId = useId();
  const { method } = option;
  const missing = method !== "combined" && activeMethod(search, method) === "words";
  return (
    <div className="relative space-y-3 rounded-xl p-4 text-sm ring-1 ring-line has-checked:ring-2 has-checked:ring-ink has-enabled:hover:ring-line-strong has-checked:hover:ring-ink">
      <label className="flex items-start gap-2.5 font-medium text-ink after:absolute after:inset-0">
        <input
          type="radio"
          name="search-method"
          className="mt-0.5"
          value={method}
          checked={checked}
          disabled={missing}
          aria-describedby={hintId}
          onChange={() => {
            onSelect(method);
          }}
        />
        {t(`ai.search.methods.${method}.name`)}
      </label>
      <p id={hintId} className="text-muted">
        {t(`ai.search.methods.${method}.description`)}
        {missing && (
          <span className="mt-1 block font-medium text-warning-ink">
            {t(method === "ai" ? "ai.search.needsAssistant" : "ai.search.needsEmbeddings")}
          </span>
        )}
      </p>
      <Points title={t("ai.search.pros")} points={option.pros} good />
      <Points title={t("ai.search.cons")} points={option.cons} />
    </div>
  );
}

/** A titled list of pros or cons. */
function Points({
  title,
  points,
  good = false,
}: {
  title: string;
  points: Option["pros" | "cons"];
  good?: boolean;
}) {
  const { t } = useTranslation();
  const Icon = good ? Plus : Minus;
  const color = good ? "text-ink" : "text-muted";
  return (
    <div>
      <p className="sr-only">{title}</p>
      <ul className="space-y-1.5">
        {points.map((point) => (
          <li key={point} className="flex items-start gap-2">
            <Icon aria-hidden className={`mt-0.5 size-4 shrink-0 ${color}`} />
            {t(`ai.search.points.${point}`)}
          </li>
        ))}
      </ul>
    </div>
  );
}

/** Estimate the input of one search, with its price when the assistant task has one. */
function SearchCost({ settings, files }: { settings: Settings; files: number }) {
  const { t, i18n } = useTranslation();
  const tokens = files * TOKENS_PER_FILE;
  const pricing = settings.tasks.find((task) => task.task === "assistant")?.pricing;
  const cost =
    pricing &&
    new Intl.NumberFormat(i18n.language, {
      style: "currency",
      currency: pricing.currency,
      maximumSignificantDigits: 2,
    }).format((tokens / 1_000_000) * Number(pricing.input_per_million_tokens));
  return (
    <p className="mt-2 text-xs text-muted">
      {t("ai.search.tokens", { tokens: new Intl.NumberFormat(i18n.language).format(tokens) })}{" "}
      {cost && t("ai.search.price", { cost })}
    </p>
  );
}
