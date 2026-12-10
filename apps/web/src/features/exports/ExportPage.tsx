import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useParams } from "@tanstack/react-router";
import { Download } from "lucide-react";
import { useTranslation } from "react-i18next";

import { Alert, Button, Card, PageHeader, Spinner } from "../../components/ui";
import { api, unwrap, type Schemas } from "../../lib/api/client";
import { errorMessage } from "../../lib/errors";
import { formatBytes, formatDateTime } from "../../lib/format";
import { useOrganization } from "../../lib/session";

const POLL_MS = 5000;
const LINK =
  "inline-flex items-center gap-2 rounded-md bg-white px-3 py-2 text-sm font-semibold shadow-sm ring-1 ring-inset ring-neutral-300 hover:bg-neutral-50 focus-visible:outline-2 focus-visible:outline-indigo-600 dark:bg-neutral-800 dark:ring-neutral-600 dark:hover:bg-neutral-700";

type Export = Schemas["ExportOut"];

/** Tell whether an export still waits or runs. */
function active(item: Export): boolean {
  return item.status === "pending" || item.status === "running";
}

/** Exports of the organization: start one, follow it and download the archive; admins only. */
export function ExportPage() {
  const { t, i18n } = useTranslation();
  const { orgSlug } = useParams({ from: "/org-admin/$orgSlug/export" });
  const { organization, isPending } = useOrganization(orgSlug);
  const queryClient = useQueryClient();
  const orgId = organization?.id ?? "";
  const queryKey = ["org-exports", orgId];
  const exports = useQuery({
    queryKey,
    queryFn: () =>
      unwrap(api.GET("/api/v1/orgs/{org_id}/exports", { params: { path: { org_id: orgId } } })),
    enabled: organization?.role === "admin",
    refetchInterval: (query) => (query.state.data?.some(active) ? POLL_MS : false),
  });
  const start = useMutation({
    mutationFn: () =>
      unwrap(api.POST("/api/v1/orgs/{org_id}/exports", { params: { path: { org_id: orgId } } })),
    onSuccess: () => queryClient.invalidateQueries({ queryKey }),
  });
  if (isPending) return <Spinner label={t("common.loading")} />;
  if (!organization) return <Alert>{t("errors.not_found")}</Alert>;
  if (organization.role !== "admin") return <Alert>{t("errors.forbidden")}</Alert>;
  const when = (value: string) => formatDateTime(value, i18n.language);

  /** Describe the state of one export. */
  function describe(item: Export): string {
    switch (item.status) {
      case "pending":
        return t("exports.pending");
      case "running":
        return t("exports.running");
      case "ready":
        return t("exports.ready", {
          files: item.file_count ?? 0,
          assets: item.asset_count ?? 0,
          size: formatBytes(item.size ?? 0, i18n.language),
          date: item.expires_at ? when(item.expires_at) : "",
        });
      case "expired":
        return t("exports.expired");
      default:
        return t("exports.failed", {
          reason: t(`errors.${item.error_code ?? "internal_error"}`, {
            defaultValue: t("errors.internal_error"),
          }),
        });
    }
  }

  return (
    <>
      <PageHeader
        title={t("exports.title", { organization: organization.name })}
        actions={
          <Button
            busy={start.isPending}
            disabled={start.isPending || exports.data?.some(active)}
            onClick={() => {
              start.mutate();
            }}
          >
            {t("exports.start")}
          </Button>
        }
      />
      <div className="space-y-6">
        <Card>
          <div className="space-y-2 text-sm text-neutral-700 dark:text-neutral-300">
            <p>{t("exports.intro")}</p>
            <p>{t("exports.contents")}</p>
          </div>
        </Card>
        {start.isError && <Alert>{errorMessage(start.error, t)}</Alert>}
        <Card title={t("exports.list")}>
          {exports.isPending && <Spinner label={t("common.loading")} />}
          {exports.isError && <Alert>{errorMessage(exports.error, t)}</Alert>}
          {exports.data?.length === 0 && (
            <p className="text-sm text-neutral-500">{t("exports.empty")}</p>
          )}
          {exports.data && exports.data.length > 0 && (
            <ul className="divide-y divide-neutral-200 dark:divide-neutral-800">
              {exports.data.map((item) => (
                <li key={item.id} className="flex flex-wrap items-center gap-3 py-3 text-sm">
                  <div className="min-w-48 flex-1">
                    <p className="font-medium">{when(item.created_at)}</p>
                    <p className="text-neutral-600 dark:text-neutral-400">{describe(item)}</p>
                  </div>
                  {item.status === "ready" && (
                    <a
                      href={`/api/v1/orgs/${orgId}/exports/${item.id}/download`}
                      className={LINK}
                      aria-label={t("exports.downloadOf", { date: when(item.created_at) })}
                    >
                      <Download aria-hidden className="size-4" />
                      {t("exports.download")}
                    </a>
                  )}
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>
    </>
  );
}
