import { useInfiniteQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { CloudUpload } from "lucide-react";
import { useTranslation } from "react-i18next";

import { Alert, Button, Card, EmptyState, Spinner } from "../../components/ui";
import { api, type Schemas, unwrap } from "../../lib/api/client";
import { errorMessage } from "../../lib/errors";
import { formatBytes, formatDateTime } from "../../lib/format";
import type { Organization } from "../../lib/session";
import { useUploads } from "./UploadProvider";

const PAGE_SIZE = 50;
const POLL_MS = 5000;

type UploadRecord = Schemas["UploadRecordOut"];

/** State of a recorded upload, with the reason when it did not finish. */
function RecordStatus({ record }: { record: UploadRecord }) {
  const { t } = useTranslation();
  if (record.status === "failed") {
    const code = record.error_code ?? "upload_failed";
    return (
      <span className="text-red-700 dark:text-red-300">
        {t(`errors.${code}`, { defaultValue: t("errors.upload_failed") })}
      </span>
    );
  }
  return t(`uploads.statuses.${record.error_code === "expired" ? "expired" : record.status}`);
}

/** The member's own uploads from the server, newest first, without the files of the queue. */
export function UploadHistory({ organization }: { organization: Organization }) {
  const { t, i18n } = useTranslation();
  const uploads = useUploads(organization.id);
  const history = useInfiniteQuery({
    queryKey: ["uploads", organization.id],
    initialPageParam: undefined as string | undefined,
    queryFn: ({ pageParam, signal }) =>
      unwrap(
        api.GET("/api/v1/orgs/{org_id}/uploads", {
          params: {
            path: { org_id: organization.id },
            query: { limit: PAGE_SIZE, cursor: pageParam },
          },
          signal,
        }),
      ),
    getNextPageParam: (page) => page.next_cursor ?? undefined,
    refetchInterval: ({ state }) =>
      state.data?.pages.some((page) => page.items.some((item) => item.status === "verifying"))
        ? POLL_MS
        : false,
  });
  if (history.isPending) return <Spinner label={t("common.loading")} />;
  if (!history.data) return <Alert>{errorMessage(history.error, t)}</Alert>;
  const queued = new Set(uploads.items.map((item) => item.uploadId));
  const records = history.data.pages
    .flatMap((page) => page.items)
    .filter((record) => !queued.has(record.id));
  if (records.length === 0) {
    if (uploads.items.length > 0) return null;
    return (
      <EmptyState
        icon={<CloudUpload aria-hidden className="size-10 text-neutral-400" />}
        title={t("uploads.emptyTitle")}
      >
        {t("uploads.empty")}
      </EmptyState>
    );
  }
  return (
    <>
      <Card title={t("uploads.history")}>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <caption className="sr-only">{t("uploads.history")}</caption>
            <thead className="text-xs uppercase text-neutral-500">
              <tr>
                <th scope="col" className="py-2 pr-4">
                  {t("library.name")}
                </th>
                <th scope="col" className="py-2 pr-4">
                  {t("library.size")}
                </th>
                <th scope="col" className="py-2 pr-4">
                  {t("library.status")}
                </th>
                <th scope="col" className="py-2">
                  {t("uploads.started")}
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-neutral-200 dark:divide-neutral-800">
              {records.map((record) => (
                <tr key={record.id}>
                  <td className="max-w-xs truncate py-2 pr-4" title={record.name}>
                    {record.asset_id ? (
                      <Link
                        to="/app/$orgSlug/assets/$assetId"
                        params={{ orgSlug: organization.slug, assetId: record.asset_id }}
                        className="font-medium text-indigo-600 hover:underline dark:text-indigo-400"
                      >
                        {record.name}
                      </Link>
                    ) : (
                      record.name
                    )}
                  </td>
                  <td className="whitespace-nowrap py-2 pr-4">
                    {formatBytes(record.size, i18n.language)}
                  </td>
                  <td className="py-2 pr-4">
                    <RecordStatus record={record} />
                  </td>
                  <td className="whitespace-nowrap py-2">
                    {formatDateTime(record.created_at, i18n.language)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>
      {history.hasNextPage && (
        <div className="flex justify-center">
          <Button
            variant="secondary"
            busy={history.isFetchingNextPage}
            onClick={() => void history.fetchNextPage()}
          >
            {t("common.loadMore")}
          </Button>
        </div>
      )}
    </>
  );
}
