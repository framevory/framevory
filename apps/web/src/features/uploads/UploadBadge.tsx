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
  const color =
    failed > 0
      ? "bg-red-100 text-red-800 dark:bg-red-950 dark:text-red-200"
      : "bg-indigo-100 text-indigo-800 dark:bg-indigo-950 dark:text-indigo-200";
  return (
    <span className={`ml-auto rounded-full px-2 py-0.5 text-xs font-semibold ${color}`}>
      <span aria-hidden>{count}</span>
      <span className="sr-only">
        {t(failed > 0 ? "uploads.failedCount" : "uploads.activeCount", { count })}
      </span>
    </span>
  );
}
