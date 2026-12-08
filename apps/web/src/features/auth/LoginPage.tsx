import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery } from "@tanstack/react-query";
import { useNavigate, useSearch } from "@tanstack/react-router";
import { useForm } from "react-hook-form";
import { useTranslation } from "react-i18next";
import { z } from "zod";

import { Alert, AuthLayout, Button, Field, Input } from "../../components/ui";
import { api, unwrap } from "../../lib/api/client";
import { errorMessage } from "../../lib/errors";
import { useRefreshSession } from "../../lib/session";

const schema = z.object({
  email: z.string().trim().min(3),
  password: z.string().min(1),
});

type Values = z.infer<typeof schema>;

/** Return a same-site path to continue to after sign-in. */
export function safeRedirect(target: string | undefined): string {
  return target?.startsWith("/") && !target.startsWith("//") ? target : "/";
}

/** Email and password sign-in with external providers when configured. */
export function LoginPage() {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const refresh = useRefreshSession();
  const search: { redirect?: string; error?: string } = useSearch({ strict: false });
  const providers = useQuery({
    queryKey: ["oidc-providers"],
    queryFn: ({ signal }) => unwrap(api.GET("/api/v1/auth/oidc/providers", { signal })),
  });
  const form = useForm<Values>({ resolver: zodResolver(schema) });
  const login = useMutation({
    mutationFn: (values: Values) => unwrap(api.POST("/api/v1/auth/login", { body: values })),
    onSuccess: async () => {
      await refresh();
      await navigate({ to: safeRedirect(search.redirect) });
    },
  });

  return (
    <AuthLayout title={t("login.title")}>
      <form
        noValidate
        className="space-y-4"
        onSubmit={(event) =>
          void form.handleSubmit((values) => {
            login.mutate(values);
          })(event)
        }
      >
        {search.error && !login.isError && (
          <Alert>{t(`errors.${search.error}`, { defaultValue: t("errors.oidc_failed") })}</Alert>
        )}
        {login.isError && <Alert>{errorMessage(login.error, t)}</Alert>}
        <Field
          label={t("fields.email")}
          error={form.formState.errors.email && t("validation.email")}
        >
          {(id, describedBy) => (
            <Input
              id={id}
              type="email"
              autoComplete="username"
              aria-describedby={describedBy}
              {...form.register("email")}
            />
          )}
        </Field>
        <Field
          label={t("fields.password")}
          error={form.formState.errors.password && t("validation.required")}
        >
          {(id, describedBy) => (
            <Input
              id={id}
              type="password"
              autoComplete="current-password"
              aria-describedby={describedBy}
              {...form.register("password")}
            />
          )}
        </Field>
        <Button type="submit" className="w-full" busy={login.isPending}>
          {t("login.submit")}
        </Button>
      </form>
      {providers.data && providers.data.length > 0 && (
        <div className="mt-6 space-y-2 border-t border-neutral-200 pt-6 dark:border-neutral-800">
          {providers.data.map((provider) => (
            <a
              key={provider.id}
              href={`/api/v1/auth/oidc/${encodeURIComponent(provider.id)}/start`}
              className="flex w-full justify-center rounded-md px-3 py-2 text-sm font-semibold ring-1 ring-inset ring-neutral-300 hover:bg-neutral-50 dark:ring-neutral-600 dark:hover:bg-neutral-800"
            >
              {t("login.withProvider", { provider: provider.display_name })}
            </a>
          ))}
        </div>
      )}
    </AuthLayout>
  );
}
