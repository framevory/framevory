import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation } from "@tanstack/react-query";
import { Navigate, useNavigate } from "@tanstack/react-router";
import { useEffect, useState } from "react";
import { useForm, useWatch } from "react-hook-form";
import { useTranslation } from "react-i18next";
import { z } from "zod";

import { Alert, AuthLayout, Button, Field, Input, Spinner } from "../../components/ui";
import { api, unwrap } from "../../lib/api/client";
import { errorMessage } from "../../lib/errors";
import { clearFragment, readFragmentParam, slugify } from "../../lib/fragment";
import { useRefreshSession, useSetupStatus } from "../../lib/session";

export const MIN_PASSWORD_LENGTH = 12;

const schema = z.object({
  email: z.email(),
  display_name: z.string().trim().min(1).max(200),
  password: z.string().min(MIN_PASSWORD_LENGTH).max(1024),
  organization_name: z.string().trim().min(1).max(200),
  organization_slug: z.string().regex(/^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/),
});

type Values = z.infer<typeof schema>;

/** First-run setup that creates the instance admin and the first organization. */
export function SetupPage() {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const refresh = useRefreshSession();
  const status = useSetupStatus();
  const [token] = useState(() => readFragmentParam("token"));
  useEffect(() => {
    if (token) clearFragment();
  }, [token]);
  const form = useForm<Values>({ resolver: zodResolver(schema) });
  const slug = useWatch({ control: form.control, name: "organization_slug" });
  const [editing, setEditing] = useState(false);
  const complete = useMutation({
    mutationFn: (values: Values) =>
      unwrap(api.POST("/api/v1/setup/complete", { body: { ...values, token: token ?? "" } })),
    onSuccess: async () => {
      await refresh();
      await navigate({ to: "/" });
    },
  });
  const errors = form.formState.errors;
  const showAddress = editing || !!errors.organization_slug;

  if (status.isPending) return <Spinner label={t("common.loading")} />;
  if (status.data && !status.data.setup_required && !complete.isSuccess) return <Navigate to="/" />;

  return (
    <AuthLayout title={t("setup.title")} intro={token && t("setup.intro")}>
      {!token ? (
        <Alert tone="info">{t("setup.needsToken")}</Alert>
      ) : (
        <form
          noValidate
          className="space-y-4"
          onSubmit={(event) =>
            void form.handleSubmit((values) => {
              complete.mutate(values);
            })(event)
          }
        >
          {complete.isError && <Alert>{errorMessage(complete.error, t)}</Alert>}
          <Field
            label={t("fields.displayName")}
            error={errors.display_name && t("validation.required")}
          >
            {(id, describedBy) => (
              <Input
                id={id}
                autoComplete="name"
                aria-describedby={describedBy}
                {...form.register("display_name")}
              />
            )}
          </Field>
          <Field label={t("fields.email")} error={errors.email && t("validation.email")}>
            {(id, describedBy) => (
              <Input
                id={id}
                type="email"
                autoComplete="email"
                aria-describedby={describedBy}
                {...form.register("email")}
              />
            )}
          </Field>
          <Field
            label={t("fields.password")}
            hint={t("validation.passwordHint", { count: MIN_PASSWORD_LENGTH })}
            error={errors.password && t("validation.passwordHint", { count: MIN_PASSWORD_LENGTH })}
          >
            {(id, describedBy) => (
              <Input
                id={id}
                type="password"
                autoComplete="new-password"
                aria-describedby={describedBy}
                {...form.register("password")}
              />
            )}
          </Field>
          <Field
            label={t("fields.organizationName")}
            hint={
              slug &&
              !showAddress && (
                <>
                  {t("setup.address", { address: `${globalThis.location.host}/app/${slug}` })}{" "}
                  <button
                    type="button"
                    className="link"
                    onClick={() => {
                      setEditing(true);
                    }}
                  >
                    {t("setup.changeAddress")}
                  </button>
                </>
              )
            }
            error={errors.organization_name && t("validation.required")}
          >
            {(id, describedBy) => (
              <Input
                id={id}
                aria-describedby={describedBy}
                {...form.register("organization_name", {
                  onChange: (event: { target: { value: string } }) => {
                    if (!editing) {
                      form.setValue("organization_slug", slugify(event.target.value));
                    }
                  },
                })}
              />
            )}
          </Field>
          {showAddress && (
            <Field
              label={t("fields.organizationSlug")}
              hint={t("validation.slugHint")}
              error={errors.organization_slug && t("validation.slugHint")}
            >
              {(id, describedBy) => (
                <Input
                  id={id}
                  aria-describedby={describedBy}
                  {...form.register("organization_slug")}
                />
              )}
            </Field>
          )}
          <Button type="submit" className="w-full" busy={complete.isPending}>
            {t("setup.submit")}
          </Button>
        </form>
      )}
    </AuthLayout>
  );
}
