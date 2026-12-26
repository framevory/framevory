import { Ban, RotateCcw } from "lucide-react";
import { useTranslation } from "react-i18next";

import { Button, Card } from "../../components/ui";
import { errorMessage } from "../../lib/errors";
import type { UploadItem } from "../../lib/uploadQueue";
import { useUploads } from "./UploadProvider";

/** Describe the state of one queued file. */
function statusText(item: UploadItem, t: ReturnType<typeof useTranslation>["t"]): string {
  switch (item.status) {
    case "completed":
      return t("library.uploaded");
    case "failed":
      return errorMessage(item.error, t);
    case "cancelled":
      return t("uploads.cancelled");
    case "waiting":
      return t("library.waiting");
    case "running":
      return item.progress
        ? t(`library.phase.${item.progress.phase}`, {
            percent: Math.round(item.progress.fraction * 100),
          })
        : t("library.waiting");
  }
}

/** Files of this session that wait, upload or stopped, with cancel and retry. */
export function UploadList({ orgId }: { orgId: string }) {
  const { t } = useTranslation();
  const uploads = useUploads(orgId);
  if (uploads.items.length === 0) return null;
  const stopped = uploads.items.some(
    (item) => item.status === "failed" || item.status === "cancelled",
  );
  return (
    <Card
      title={t("uploads.current")}
      actions={
        stopped && (
          <Button variant="ghost" onClick={uploads.clearStopped}>
            {t("uploads.clearStopped")}
          </Button>
        )
      }
    >
      <ul
        aria-live="polite"
        className="divide-y divide-neutral-200 text-sm dark:divide-neutral-800"
      >
        {uploads.items.map((item) => (
          <li key={item.id} className="flex flex-wrap items-center gap-x-4 gap-y-1 py-2">
            <span className="min-w-0 flex-1 truncate" title={item.path}>
              {item.path}
            </span>
            <span
              className={`shrink-0 ${item.status === "failed" ? "text-red-600 dark:text-red-400" : "text-neutral-500"}`}
            >
              {statusText(item, t)}
            </span>
            {item.status === "running" && item.progress && (
              <progress
                className="h-1.5 w-24 shrink-0 accent-indigo-600"
                max={1}
                value={item.progress.fraction}
                aria-label={t("uploads.progressOf", { name: item.path })}
              />
            )}
            {(item.status === "waiting" || item.status === "running") && (
              <Button
                variant="ghost"
                aria-label={t("uploads.cancelName", { name: item.path })}
                onClick={() => {
                  uploads.cancel(item.id);
                }}
              >
                <Ban aria-hidden className="size-4" />
                {t("uploads.cancel")}
              </Button>
            )}
            {(item.status === "failed" || item.status === "cancelled") && (
              <Button
                variant="ghost"
                aria-label={t("uploads.retryName", { name: item.path })}
                onClick={() => {
                  uploads.retry(item.id);
                }}
              >
                <RotateCcw aria-hidden className="size-4" />
                {t("uploads.retry")}
              </Button>
            )}
          </li>
        ))}
      </ul>
    </Card>
  );
}
