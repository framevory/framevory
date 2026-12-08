import { useInfiniteQuery, useQueryClient } from "@tanstack/react-query";
import { useParams } from "@tanstack/react-router";
import { Download, ImageIcon, Upload } from "lucide-react";
import { useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import { Alert, Button, Card, PageHeader, Spinner } from "../../components/ui";
import { api, unwrap } from "../../lib/api/client";
import { errorMessage } from "../../lib/errors";
import { formatBytes, formatDateTime } from "../../lib/format";
import { type Organization, useOrganization } from "../../lib/session";
import { uploadFile, type UploadProgress } from "../../lib/upload";

const ACCEPT = "image/*,video/*,.dng,.cr2,.cr3,.nef,.arw,.orf,.rw2,.raf,.pef,.srw,.heic,.heif";
const PAGE_SIZE = 50;

interface QueueItem {
  id: number;
  name: string;
  progress?: UploadProgress;
  result?: "completed" | "failed";
  message?: string;
}

/** The organization's library: uploads and the list of assets. */
export function LibraryPage() {
  const { t } = useTranslation();
  const { orgSlug } = useParams({ from: "/app/$orgSlug" });
  const { organization, isPending } = useOrganization(orgSlug);
  if (isPending) return <Spinner label={t("common.loading")} />;
  if (!organization) return <Alert>{t("errors.not_found")}</Alert>;
  return <Library organization={organization} />;
}

/** Header with the upload button, the upload queue and the assets. */
function Library({ organization }: { organization: Organization }) {
  const { t } = useTranslation();
  const uploads = useUploadQueue(organization.id);
  const input = useRef<HTMLInputElement>(null);
  const canUpload = organization.role !== "viewer";
  return (
    <>
      <PageHeader
        title={organization.name}
        actions={
          canUpload && (
            <>
              <input
                ref={input}
                type="file"
                multiple
                accept={ACCEPT}
                className="sr-only"
                aria-label={t("library.chooseFiles")}
                onChange={(event) => {
                  const files = Array.from(event.target.files ?? []);
                  event.target.value = "";
                  if (files.length > 0) void uploads.start(files);
                }}
              />
              <Button busy={uploads.busy} onClick={() => input.current?.click()}>
                <Upload aria-hidden className="size-4" />
                {t("library.upload")}
              </Button>
            </>
          )
        }
      />
      <div className="space-y-6">
        {uploads.queue.length > 0 && (
          <Card title={t("library.uploads")}>
            <ul aria-live="polite" className="space-y-1 text-sm">
              {uploads.queue.map((item) => (
                <li key={item.id} className="flex justify-between gap-4">
                  <span className="min-w-0 truncate">{item.name}</span>
                  <span className="shrink-0 text-neutral-500">{queueStatus(item, t)}</span>
                </li>
              ))}
            </ul>
          </Card>
        )}
        <AssetList orgId={organization.id} role={organization.role} />
      </div>
    </>
  );
}

/** Upload chosen files one after the other and keep their progress. */
function useUploadQueue(orgId: string) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const [queue, setQueue] = useState<QueueItem[]>([]);
  const [busy, setBusy] = useState(false);

  const update = (id: number, change: Partial<QueueItem>) => {
    setQueue((items) => items.map((item) => (item.id === id ? { ...item, ...change } : item)));
  };

  const start = async (files: File[]) => {
    const items = files.map((file, index) => ({ id: Date.now() + index, name: file.name }));
    setQueue((current) => [...items, ...current]);
    setBusy(true);
    for (const [index, file] of files.entries()) {
      const id = items[index]?.id ?? 0;
      try {
        const state = await uploadFile(orgId, file, (progress) => {
          update(id, { progress });
        });
        update(id, {
          result: state.status === "completed" ? "completed" : "failed",
          message: state.error_code ? t(`errors.${state.error_code}`) : undefined,
        });
      } catch (error) {
        update(id, { result: "failed", message: errorMessage(error, t) });
      }
      await queryClient.invalidateQueries({ queryKey: ["assets", orgId] });
    }
    setBusy(false);
  };

  return { queue, busy, start };
}

/** Describe the state of one queued file. */
function queueStatus(item: QueueItem, t: ReturnType<typeof useTranslation>["t"]): string {
  if (item.result === "completed") return t("library.uploaded");
  if (item.result === "failed") return item.message ?? t("library.uploadFailed");
  if (!item.progress) return t("library.waiting");
  const percent = Math.round(item.progress.fraction * 100);
  return t(`library.phase.${item.progress.phase}`, { percent });
}

/** Assets of the organization, newest first, with download links. */
function AssetList({ orgId, role }: { orgId: string; role: string }) {
  const { t, i18n } = useTranslation();
  const assets = useInfiniteQuery({
    queryKey: ["assets", orgId],
    initialPageParam: undefined as string | undefined,
    queryFn: ({ pageParam, signal }) =>
      unwrap(
        api.GET("/api/v1/orgs/{org_id}/assets", {
          params: { path: { org_id: orgId }, query: { limit: PAGE_SIZE, cursor: pageParam } },
          signal,
        }),
      ),
    getNextPageParam: (page) => page.next_cursor ?? undefined,
  });
  if (assets.isPending) return <Spinner label={t("common.loading")} />;
  if (assets.isError) return <Alert>{errorMessage(assets.error, t)}</Alert>;
  const items = assets.data.pages.flatMap((page) => page.items);
  if (items.length === 0) {
    return (
      <Card>
        <div className="flex flex-col items-center gap-3 py-10 text-center">
          <ImageIcon aria-hidden className="size-10 text-neutral-400" />
          <h2 className="text-lg font-semibold">{t("home.emptyLibraryTitle")}</h2>
          <p className="max-w-md text-sm text-neutral-600 dark:text-neutral-300">
            {t("home.emptyLibrary", { role: t(`roles.${role}`) })}
          </p>
        </div>
      </Card>
    );
  }
  return (
    <Card>
      <div className="overflow-x-auto">
        <table className="w-full text-left text-sm">
          <thead className="text-xs uppercase text-neutral-500">
            <tr>
              <th className="py-2 pr-4 font-medium">{t("library.name")}</th>
              <th className="py-2 pr-4 font-medium">{t("library.type")}</th>
              <th className="py-2 pr-4 font-medium">{t("library.size")}</th>
              <th className="py-2 pr-4 font-medium">{t("library.status")}</th>
              <th className="py-2 pr-4 font-medium">{t("library.added")}</th>
              <th className="py-2 font-medium">
                <span className="sr-only">{t("library.download")}</span>
              </th>
            </tr>
          </thead>
          <tbody className="divide-y divide-neutral-200 dark:divide-neutral-800">
            {items.map((asset) => (
              <tr key={asset.id}>
                <td className="max-w-xs truncate py-2 pr-4 font-medium">{asset.name}</td>
                <td className="py-2 pr-4 text-neutral-600 dark:text-neutral-300">
                  {asset.media_type ?? "—"}
                </td>
                <td className="py-2 pr-4 tabular-nums">{formatBytes(asset.size, i18n.language)}</td>
                <td className="py-2 pr-4">{t(`library.statuses.${asset.status}`)}</td>
                <td className="py-2 pr-4 text-neutral-600 dark:text-neutral-300">
                  {formatDateTime(asset.created_at, i18n.language)}
                </td>
                <td className="py-2 text-right">
                  {asset.status !== "missing" && (
                    <a
                      href={`/api/v1/orgs/${orgId}/assets/${asset.id}/download`}
                      className="inline-flex items-center gap-1 text-indigo-600 hover:underline dark:text-indigo-400"
                      aria-label={t("library.downloadName", { name: asset.name })}
                    >
                      <Download aria-hidden className="size-4" />
                    </a>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {assets.hasNextPage && (
        <div className="mt-4 flex justify-center">
          <Button
            variant="secondary"
            busy={assets.isFetchingNextPage}
            onClick={() => void assets.fetchNextPage()}
          >
            {t("library.loadMore")}
          </Button>
        </div>
      )}
    </Card>
  );
}
