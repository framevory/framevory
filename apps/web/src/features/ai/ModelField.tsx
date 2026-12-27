import { useState } from "react";
import { useTranslation } from "react-i18next";

import { Button, Field, Input, Select } from "../../components/ui";
import type { Schemas } from "../../lib/api/client";

const TYPE_ID = "::type-an-id";

/** Model of a provider: selected from the list that the provider gives now, or a typed ID. */
export function ModelField({
  label,
  value,
  onChange,
  models,
  loading = false,
  failure,
  error,
}: {
  label: string;
  value: string;
  onChange: (model: string) => void;
  models?: Schemas["ModelOut"][];
  loading?: boolean;
  failure?: string;
  error?: string;
}) {
  const { t } = useTranslation();
  const [typing, setTyping] = useState(false);
  const choices = models ?? [];
  const selecting = loading || (choices.length > 0 && !typing);
  let hint = t("ai.modelHint");
  if (loading) hint = t("ai.modelsLoading");
  else if (failure) hint = t("ai.modelsFailed", { reason: failure });
  else if (models?.length === 0) hint = t("ai.modelsEmpty");
  else if (selecting) hint = t("ai.modelsLive");
  return (
    <div className="space-y-2">
      <Field label={label} hint={hint} error={error}>
        {(id, describedBy) =>
          selecting ? (
            <Select
              id={id}
              aria-describedby={describedBy}
              disabled={loading}
              value={value}
              onChange={(event) => {
                if (event.target.value === TYPE_ID) setTyping(true);
                else onChange(event.target.value);
              }}
            >
              <option value="">{t("ai.selectModel")}</option>
              {value && !choices.some((model) => model.id === value) && (
                <option value={value}>{value}</option>
              )}
              {choices.map((model) => (
                <option key={model.id} value={model.id}>
                  {model.name && model.name !== model.id ? `${model.name} (${model.id})` : model.id}
                </option>
              ))}
              {!loading && <option value={TYPE_ID}>{t("ai.typeModel")}</option>}
            </Select>
          ) : (
            <Input
              id={id}
              autoComplete="off"
              aria-describedby={describedBy}
              value={value}
              onChange={(event) => {
                onChange(event.target.value);
              }}
            />
          )
        }
      </Field>
      {typing && choices.length > 0 && (
        <Button
          variant="ghost"
          onClick={() => {
            setTyping(false);
          }}
        >
          {t("ai.showModels")}
        </Button>
      )}
    </div>
  );
}
