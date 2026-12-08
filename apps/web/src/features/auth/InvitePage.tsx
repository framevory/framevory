import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";
import { useEffect, useState } from "react";
import { useForm } from "react-hook-form";
import { useTranslation } from "react-i18next";
import { z } from "zod";

import { Alert, AuthLayout, Button, Field, Input, Spinner } from "../../components/ui";
import { api, unwrap } from "../../lib/api/client";
import { errorMessage } from "../../lib/errors";
import { clearFragment, readFragmentParam } from "../../lib/fragment";
import { useRefreshSession, useSession } from "../../lib/session";
import { MIN_PASSWORD_LENGTH } from "./SetupPage";

const PENDING_TOKEN_KEY = "framevory.pendingInvitation";

const schema = z.object({
  display_name: z.string().trim().min(1).max(200),
  password: z.string().min(MIN_PASSWORD_LENGTH).max(1024),
});

type Values = z.infer<typeof schema>;

/** Keep the invitation token for this tab so it survives a detour through sign-in. */
function useInvitationToken(): string | undefined {
  const [token] = useState(
    () => readFragmentParam("token") ?? sessionStorage.getItem(PENDING_TOKEN_KEY) ?? undefined,
  );
  useEffect(() => {
    if (token) {
      sessionStorage.setItem(PENDING_TOKEN_KEY, token);
      clearFragment();
    }
  }, [token]);
  return token;
}

/** Accept an invitation, creating an account first when the address has none. */
export function InvitePage() {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const refresh = useRefreshSession();
  const token = useInvitationToken();
  const session = useSession();
  const preview = useQuery({
    queryKey: ["invitation", token],
    queryFn: () =>
      unwrap(api.POST("/api/v1/invitations/preview", { body: { token: token ?? "" } })),
    enabled: Boolean(token),
    retry: false,
  });
  const form = useForm<Values>({ resolver: zodResolver(schema) });
  const accept = useMutation({
    mutationFn: (values?: Values) =>
      unwrap(api.POST("/api/v1/invitations/accept", { body: { token: token ?? "", ...values } })),
    onSuccess: async () => {
      sessionStorage.removeItem(PENDING_TOKEN_KEY);
      await refresh();
      await navigate({ to: "/" });
    },
  });

  if (!token) {
    return (
      <AuthLayout title={t("invite.title")}>
        <Alert>{t("errors.invalid_invitation")}</Alert>
      </AuthLayout>
    );
  }
  if (preview.isPending || session.isPending) return <Spinner label={t("common.loading")} />;
  if (preview.isError) {
    return (
      <AuthLayout title={t("invite.title")}>
        <Alert>{errorMessage(preview.error, t)}</Alert>
      </AuthLayout>
    );
  }

  const invitation = preview.data;
  const user = session.data;
  return (
    <AuthLayout title={t("invite.title")}>
      <div className="space-y-4">
        <p className="text-sm">
          {t("invite.summary", {
            organization: invitation.organization_name,
            role: t(`roles.${invitation.role}`),
            email: invitation.email,
          })}
        </p>
        {accept.isError && <Alert>{errorMessage(accept.error, t)}</Alert>}
        {user ? (
          user.email === invitation.email ? (
            <Button
              className="w-full"
              busy={accept.isPending}
              onClick={() => {
                accept.mutate(undefined);
              }}
            >
              {t("invite.accept")}
            </Button>
          ) : (
            <Alert>{t("errors.invitation_email_mismatch")}</Alert>
          )
        ) : (
          <>
            <form
              noValidate
              className="space-y-4"
              onSubmit={(event) =>
                void form.handleSubmit((values) => {
                  accept.mutate(values);
                })(event)
              }
            >
              <Field
                label={t("fields.displayName")}
                error={form.formState.errors.display_name && t("validation.required")}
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
              <Field
                label={t("fields.password")}
                hint={t("validation.passwordHint", { count: MIN_PASSWORD_LENGTH })}
                error={
                  form.formState.errors.password &&
                  t("validation.passwordHint", { count: MIN_PASSWORD_LENGTH })
                }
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
              <Button type="submit" className="w-full" busy={accept.isPending}>
                {t("invite.createAccount")}
              </Button>
            </form>
            <p className="text-center text-sm">
              <Link
                to="/login"
                search={{ redirect: "/invite" }}
                className="font-medium text-indigo-600 hover:underline dark:text-indigo-400"
              >
                {t("invite.haveAccount")}
              </Link>
            </p>
          </>
        )}
      </div>
    </AuthLayout>
  );
}
