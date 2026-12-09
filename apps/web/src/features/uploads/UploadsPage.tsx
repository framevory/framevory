import { useParams } from "@tanstack/react-router";
import { CloudUpload } from "lucide-react";
import { useTranslation } from "react-i18next";

import { Alert, EmptyState, PageHeader } from "../../components/ui";
import type { Organization } from "../../lib/session";
import { OrgPage } from "../library/OrgPage";
import { UploadButtons } from "./UploadButtons";
import { UploadList } from "./UploadList";
import { useUploads } from "./UploadProvider";

/** Files and folders sent to the organization's managed storage. */
export function UploadsPage() {
  const { orgSlug } = useParams({ from: "/app/$orgSlug/uploads" });
  return (
    <OrgPage orgSlug={orgSlug}>{(organization) => <Uploads organization={organization} />}</OrgPage>
  );
}

/** Upload buttons and the queue, or a note for viewers. */
function Uploads({ organization }: { organization: Organization }) {
  const { t } = useTranslation();
  const uploads = useUploads(organization.id);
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
        {uploads.items.length === 0 ? (
          <EmptyState
            icon={<CloudUpload aria-hidden className="size-10 text-neutral-400" />}
            title={t("uploads.emptyTitle")}
          >
            {t("uploads.empty")}
          </EmptyState>
        ) : (
          <UploadList orgId={organization.id} />
        )}
      </div>
    </>
  );
}
