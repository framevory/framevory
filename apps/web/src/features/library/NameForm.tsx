import { zodResolver } from "@hookform/resolvers/zod";
import type { ReactNode } from "react";
import { useForm } from "react-hook-form";
import { useTranslation } from "react-i18next";
import { z } from "zod";

import { Alert, Button, Field, Input, Textarea } from "../../components/ui";
import { errorMessage } from "../../lib/errors";

const schema = z.object({
  name: z.string().trim().min(1).max(200),
  description: z.string().trim().max(2000),
});

export type NameValues = z.infer<typeof schema>;

/** Name and description of a collection or an event; children are more fields. */
export function NameForm({
  defaults = { name: "", description: "" },
  submitLabel,
  busy,
  error,
  children,
  onSubmit,
}: {
  defaults?: NameValues;
  submitLabel: string;
  busy: boolean;
  error: unknown;
  children?: ReactNode;
  onSubmit: (values: NameValues) => void;
}) {
  const { t } = useTranslation();
  const form = useForm<NameValues>({ resolver: zodResolver(schema), defaultValues: defaults });
  const errors = form.formState.errors;
  return (
    <form
      noValidate
      className="space-y-4"
      onSubmit={(event) => void form.handleSubmit(onSubmit)(event)}
    >
      <Field label={t("fields.name")} error={errors.name && t("validation.length", { max: 200 })}>
        {(id, describedBy) => (
          <Input id={id} data-autofocus aria-describedby={describedBy} {...form.register("name")} />
        )}
      </Field>
      <Field
        label={t("fields.description")}
        error={errors.description && t("validation.lengthOptional", { max: 2000 })}
      >
        {(id, describedBy) => (
          <Textarea
            id={id}
            rows={3}
            aria-describedby={describedBy}
            {...form.register("description")}
          />
        )}
      </Field>
      {children}
      {error !== null && error !== undefined && <Alert>{errorMessage(error, t)}</Alert>}
      <div className="flex justify-end">
        <Button type="submit" busy={busy}>
          {submitLabel}
        </Button>
      </div>
    </form>
  );
}
