import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useSearch } from "@tanstack/react-router";
import { useForm } from "react-hook-form";
import { useTranslation } from "react-i18next";
import { z } from "zod";

import { Alert, Button, Card, Field, Input, PageHeader } from "../../components/ui";
import { api, unwrap } from "../../lib/api/client";
import { errorMessage } from "../../lib/errors";
import { useSession } from "../../lib/session";
import { MIN_PASSWORD_LENGTH } from "../auth/SetupPage";

const passwordSchema = z
  .object({
    current_password: z.string().min(1),
    new_password: z.string().min(MIN_PASSWORD_LENGTH).max(1024),
    confirm: z.string(),
  })
  .refine((values) => values.new_password === values.confirm, { path: ["confirm"] });

type PasswordValues = z.infer<typeof passwordSchema>;

/** Profile, password, sessions and linked sign-in providers of the signed-in user. */
export function AccountPage() {
  const { t } = useTranslation();
  const user = useSession().data;
  return (
    <>
      <PageHeader title={t("account.title")} />
      <div className="space-y-6">
        <Card title={t("account.profile")}>
          <dl className="grid grid-cols-1 gap-2 text-sm sm:grid-cols-[10rem_1fr]">
            <dt className="text-neutral-500">{t("fields.displayName")}</dt>
            <dd>{user?.display_name}</dd>
            <dt className="text-neutral-500">{t("fields.email")}</dt>
            <dd>{user?.email}</dd>
          </dl>
        </Card>
        <PasswordForm />
        <Sessions />
        <Identities />
      </div>
    </>
  );
}

/** Change the password; other sessions are signed out by the server. */
function PasswordForm() {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const form = useForm<PasswordValues>({ resolver: zodResolver(passwordSchema) });
  const change = useMutation({
    mutationFn: (values: PasswordValues) =>
      unwrap(
        api.POST("/api/v1/me/password", {
          body: { current_password: values.current_password, new_password: values.new_password },
        }),
      ),
    onSuccess: async () => {
      form.reset();
      await queryClient.invalidateQueries({ queryKey: ["my-sessions"] });
    },
  });
  const errors = form.formState.errors;
  return (
    <Card title={t("account.password")}>
      <form
        noValidate
        className="max-w-md space-y-4"
        onSubmit={(event) =>
          void form.handleSubmit((values) => {
            change.mutate(values);
          })(event)
        }
      >
        {change.isSuccess && <Alert tone="success">{t("account.passwordChanged")}</Alert>}
        {change.isError && <Alert>{errorMessage(change.error, t)}</Alert>}
        <Field
          label={t("fields.currentPassword")}
          error={errors.current_password && t("validation.required")}
        >
          {(id, describedBy) => (
            <Input
              id={id}
              type="password"
              autoComplete="current-password"
              aria-describedby={describedBy}
              {...form.register("current_password")}
            />
          )}
        </Field>
        <Field
          label={t("fields.newPassword")}
          hint={t("validation.passwordHint", { count: MIN_PASSWORD_LENGTH })}
          error={
            errors.new_password && t("validation.passwordHint", { count: MIN_PASSWORD_LENGTH })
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
          error={errors.confirm && t("validation.passwordsDiffer")}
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
        <Button type="submit" busy={change.isPending}>
          {t("account.changePassword")}
        </Button>
      </form>
    </Card>
  );
}

/** Active sessions with sign-out per device. */
function Sessions() {
  const { t, i18n } = useTranslation();
  const queryClient = useQueryClient();
  const sessions = useQuery({
    queryKey: ["my-sessions"],
    queryFn: () => unwrap(api.GET("/api/v1/me/sessions")),
  });
  const revoke = useMutation({
    mutationFn: (sessionId: string) =>
      unwrap(
        api.DELETE("/api/v1/me/sessions/{session_id}", {
          params: { path: { session_id: sessionId } },
        }),
      ),
    onSettled: () => queryClient.invalidateQueries({ queryKey: ["my-sessions"] }),
  });
  const format = new Intl.DateTimeFormat(i18n.language, {
    dateStyle: "medium",
    timeStyle: "short",
  });
  return (
    <Card title={t("account.sessions")}>
      {revoke.isError && <Alert>{errorMessage(revoke.error, t)}</Alert>}
      <ul className="divide-y divide-neutral-200 dark:divide-neutral-800">
        {sessions.data?.map((item) => (
          <li key={item.id} className="flex items-center gap-3 py-2 text-sm">
            <div className="flex-1">
              <p className="font-medium">
                {t(`account.method.${item.auth_method}`, { defaultValue: item.auth_method })}
                {item.current && (
                  <span className="text-neutral-500"> ({t("account.thisDevice")})</span>
                )}
              </p>
              <p className="text-neutral-500">
                {t("account.lastSeen", { time: format.format(new Date(item.last_seen_at)) })}
              </p>
            </div>
            {!item.current && (
              <Button
                variant="ghost"
                onClick={() => {
                  revoke.mutate(item.id);
                }}
              >
                {t("account.signOutDevice")}
              </Button>
            )}
          </li>
        ))}
      </ul>
    </Card>
  );
}

/** External sign-in providers linked to the account. */
function Identities() {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const search: { linked?: string } = useSearch({ strict: false });
  const providers = useQuery({
    queryKey: ["oidc-providers"],
    queryFn: () => unwrap(api.GET("/api/v1/auth/oidc/providers")),
  });
  const identities = useQuery({
    queryKey: ["my-identities"],
    queryFn: () => unwrap(api.GET("/api/v1/me/identities")),
  });
  const link = useMutation({
    mutationFn: (providerId: string) =>
      unwrap(
        api.POST("/api/v1/auth/oidc/{provider_id}/link", {
          params: { path: { provider_id: providerId } },
        }),
      ),
    onSuccess: (started) => {
      globalThis.location.assign(started.authorization_url);
    },
  });
  const unlink = useMutation({
    mutationFn: (identityId: string) =>
      unwrap(
        api.DELETE("/api/v1/me/identities/{identity_id}", {
          params: { path: { identity_id: identityId } },
        }),
      ),
    onSettled: () => queryClient.invalidateQueries({ queryKey: ["my-identities"] }),
  });
  if (!providers.data?.length && !identities.data?.length) return null;
  return (
    <Card title={t("account.identities")}>
      <div className="space-y-3">
        {search.linked && <Alert tone="success">{t("account.linked")}</Alert>}
        {(link.error ?? unlink.error) && (
          <Alert>{errorMessage(link.error ?? unlink.error, t)}</Alert>
        )}
        <ul className="divide-y divide-neutral-200 dark:divide-neutral-800">
          {identities.data?.map((identity) => (
            <li key={identity.id} className="flex items-center gap-3 py-2 text-sm">
              <span className="flex-1 truncate">{identity.issuer}</span>
              <Button
                variant="ghost"
                onClick={() => {
                  unlink.mutate(identity.id);
                }}
              >
                {t("account.unlink")}
              </Button>
            </li>
          ))}
        </ul>
        <div className="flex flex-wrap gap-2">
          {providers.data?.map((provider) => (
            <Button
              key={provider.id}
              variant="secondary"
              busy={link.isPending}
              onClick={() => {
                link.mutate(provider.id);
              }}
            >
              {t("account.link", { provider: provider.display_name })}
            </Button>
          ))}
        </div>
      </div>
    </Card>
  );
}
