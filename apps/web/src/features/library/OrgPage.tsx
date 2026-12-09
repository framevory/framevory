import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";

import { Alert, Spinner } from "../../components/ui";
import { type Organization, useOrganization } from "../../lib/session";

/** Render a page for the organization of the URL, once it is known. */
export function OrgPage({
  orgSlug,
  children,
}: {
  orgSlug: string;
  children: (organization: Organization) => ReactNode;
}) {
  const { t } = useTranslation();
  const { organization, isPending, isError } = useOrganization(orgSlug);
  if (isPending) return <Spinner label={t("common.loading")} />;
  if (isError) return <Alert>{t("errors.network")}</Alert>;
  if (!organization) return <Alert>{t("errors.not_found")}</Alert>;
  return <>{children(organization)}</>;
}
