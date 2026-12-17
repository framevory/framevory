import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { useEffect, useState } from "react";
import { useForm } from "react-hook-form";
import { useTranslation } from "react-i18next";
import { z } from "zod";

import { Alert, AuthLayout, Button, Field, Input } from "../../components/ui";
import { api, unwrap } from "../../lib/api/client";
import { errorMessage } from "../../lib/errors";
import { clearFragment, readFragmentParam } from "../../lib/fragment";
import { MIN_PASSWORD_LENGTH } from "./SetupPage";

const schema = z
  .object({
    new_password: z.string().min(MIN_PASSWORD_LENGTH).max(1024),
    confirm: z.string(),
  })
  .refine((values) => values.new_password === values.confirm, { path: ["confirm"] });

type Values = z.infer<typeof schema>;

/** Choose a new password with a one-time link from an administrator. */
export function ResetPasswordPage() {
  const { t } = useTranslation();
  const [token] = useState(() => readFragmentParam("token"));
  useEffect(() => {
    if (token) clearFragment();
  }, [token]);
  const form = useForm<Values>({ resolver: zodResolver(schema) });
  const reset = useMutation({
    mutationFn: (values: Values) =>
      unwrap(
        api.POST("/api/v1/auth/password-reset/complete", {
          body: { token: token ?? "", new_password: values.new_password },
        }),
      ),
  });

  return (
    <AuthLayout title={t("reset.title")}>
      {!token && <Alert>{t("errors.invalid_token")}</Alert>}
      {token && reset.isSuccess && (
        <div className="space-y-4">
          <Alert tone="success">{t("reset.done")}</Alert>
          <Link
            to="/login"
            className="block text-center text-sm font-medium text-indigo-600 hover:underline dark:text-indigo-400"
          >
            {t("login.title")}
          </Link>
        </div>
      )}
      {token && !reset.isSuccess && (
        <form
          noValidate
          className="space-y-4"
          onSubmit={(event) =>
            void form.handleSubmit((values) => {
              reset.mutate(values);
            })(event)
          }
        >
          {reset.isError && <Alert>{errorMessage(reset.error, t)}</Alert>}
          <Field
            label={t("fields.newPassword")}
            hint={t("validation.passwordHint", { count: MIN_PASSWORD_LENGTH })}
            error={
              form.formState.errors.new_password &&
              t("validation.passwordHint", { count: MIN_PASSWORD_LENGTH })
            }
          >
            {(id, describedBy) => (
              <Input
                id={id}
                type="password"
                autoComplete="new-password"
                aria-describedby={describedBy}
                {...form.register("new_password")}
              />
            )}
          </Field>
          <Field
            label={t("fields.confirmPassword")}
            error={form.formState.errors.confirm && t("validation.passwordsDiffer")}
          >
            {(id, describedBy) => (
              <Input
                id={id}
                type="password"
                autoComplete="new-password"
                aria-describedby={describedBy}
                {...form.register("confirm")}
              />
            )}
          </Field>
          <Button type="submit" className="w-full" busy={reset.isPending}>
            {t("reset.submit")}
          </Button>
        </form>
      )}
    </AuthLayout>
  );
}
