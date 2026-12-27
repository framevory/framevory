import { useTranslation } from "react-i18next";

import { useUploads } from "./UploadProvider";

/** Number of failed uploads, or of uploads in progress, for the sidebar link. */
export function UploadBadge({ orgId }: { orgId: string }) {
  const { t } = useTranslation();
  const { items } = useUploads(orgId);
  const failed = items.filter((item) => item.status === "failed").length;
  const active = items.filter(
    (item) => item.status === "waiting" || item.status === "running",
  ).length;
  const count = failed || active;
  if (count === 0) return null;
  const color = failed > 0 ? "bg-danger text-danger-ink" : "bg-info text-info-ink";
  return (
    <span className={`ml-auto rounded-md px-1.5 text-xs font-semibold tabular-nums ${color}`}>
      <span aria-hidden>{count}</span>
      <span className="sr-only">
        {t(failed > 0 ? "uploads.failedCount" : "uploads.activeCount", { count })}
      </span>
    </span>
  );
}
