import { useParams } from "@tanstack/react-router";
import { ImageIcon } from "lucide-react";
import { useTranslation } from "react-i18next";

import { Alert, Card, PageHeader, Spinner } from "../../components/ui";
import { useOrganization } from "../../lib/session";

/** Organization home; shows the library once media sources exist. */
export function OrgHomePage() {
  const { t } = useTranslation();
  const { orgSlug } = useParams({ from: "/app/$orgSlug" });
  const { organization, isPending } = useOrganization(orgSlug);
  if (isPending) return <Spinner label={t("common.loading")} />;
  if (!organization) return <Alert>{t("errors.not_found")}</Alert>;
  return (
    <>
      <PageHeader title={organization.name} />
      <Card>
        <div className="flex flex-col items-center gap-3 py-10 text-center">
          <ImageIcon aria-hidden className="size-10 text-neutral-400" />
          <h2 className="text-lg font-semibold">{t("home.emptyLibraryTitle")}</h2>
          <p className="max-w-md text-sm text-neutral-600 dark:text-neutral-300">
            {t("home.emptyLibrary", { role: t(`roles.${organization.role}`) })}
          </p>
        </div>
      </Card>
    </>
  );
}
