import { useParams } from "@tanstack/react-router";
import { useTranslation } from "react-i18next";

import { Alert, PageHeader } from "../../components/ui";
import type { Organization } from "../../lib/session";
import { OrgPage } from "../library/OrgPage";
import { UploadButtons } from "./UploadButtons";
import { UploadHistory } from "./UploadHistory";
import { UploadList } from "./UploadList";

/** Files and folders sent to the organization's managed storage. */
export function UploadsPage() {
  const { orgSlug } = useParams({ from: "/app/$orgSlug/uploads" });
  return (
    <OrgPage orgSlug={orgSlug}>{(organization) => <Uploads organization={organization} />}</OrgPage>
  );
}

/** Upload buttons, the queue and the history, or a note for viewers. */
function Uploads({ organization }: { organization: Organization }) {
  const { t } = useTranslation();
  if (organization.role === "viewer") return <Alert>{t("errors.forbidden")}</Alert>;
  return (
    <>
      <PageHeader
        title={t("nav.uploads")}
        actions={<UploadButtons orgId={organization.id} folder />}
      />
      <div className="space-y-4">
        <p className="max-w-3xl text-sm text-neutral-600 dark:text-neutral-300">
          {t("uploads.intro")}
        </p>
        <UploadList orgId={organization.id} />
        <UploadHistory organization={organization} />
      </div>
    </>
  );
}
