import { Navigate } from "@tanstack/react-router";
import { useTranslation } from "react-i18next";

import { AppShell } from "../components/AppShell";
import { Alert, Card, Spinner } from "../components/ui";
import { useOrganizations, useSession, useSetupStatus } from "../lib/session";

/** Send visitors to setup, sign-in or their first organization. */
export function HomeRedirect() {
  const { t } = useTranslation();
  const setup = useSetupStatus();
  const session = useSession();
  const organizations = useOrganizations(Boolean(session.data));

  if (setup.isPending) return <Spinner label={t("common.loading")} />;
  if (setup.isError) return <Alert>{t("errors.network")}</Alert>;
  if (setup.data.setup_required) return <Navigate to="/setup" />;
  if (session.isPending) return <Spinner label={t("common.loading")} />;
  if (session.isError) return <Alert>{t("errors.network")}</Alert>;
  if (!session.data) return <Navigate to="/login" />;
  if (organizations.isPending) return <Spinner label={t("common.loading")} />;
  const first = organizations.data?.[0];
  if (first) return <Navigate to="/app/$orgSlug/home" params={{ orgSlug: first.slug }} />;
  return (
    <AppShell>
      <Card title={t("home.noOrganizationTitle")}>
        <p className="text-sm text-neutral-600 dark:text-neutral-300">
          {session.data.is_instance_admin
            ? t("home.noOrganizationAdmin")
            : t("home.noOrganization")}
        </p>
      </Card>
    </AppShell>
  );
}
