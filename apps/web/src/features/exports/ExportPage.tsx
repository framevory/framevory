import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useParams } from "@tanstack/react-router";
import { Download } from "lucide-react";
import { useTranslation } from "react-i18next";

import { Row, RowNote, Rows } from "../../components/Rows";
import { State } from "../../components/State";
import { Alert, Button, buttonClass, Card, PageHeader, Spinner } from "../../components/ui";
import { api, unwrap, type Schemas } from "../../lib/api/client";
import { errorMessage } from "../../lib/errors";
import { formatBytes, formatDateTime } from "../../lib/format";
import { useOrganization } from "../../lib/session";

const POLL_MS = 5000;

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
        title={t("nav.export")}
        intro={t("exports.intro")}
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
        <p className="max-w-2xl text-sm text-muted">{t("exports.contents")}</p>
        {start.isError && <Alert>{errorMessage(start.error, t)}</Alert>}
        <Card title={t("exports.list")} flush>
          {exports.isPending && <Spinner label={t("common.loading")} />}
          {exports.isError && (
            <RowNote>
              <Alert>{errorMessage(exports.error, t)}</Alert>
            </RowNote>
          )}
          {exports.data?.length === 0 && <RowNote>{t("exports.empty")}</RowNote>}
          <Rows label={t("exports.list")}>
            {exports.data?.map((item) => (
              <Row key={item.id} title={when(item.created_at)} detail={describe(item)}>
                {active(item) && <State tone="busy">{t("exports.active")}</State>}
                {item.status === "ready" && (
                  <a
                    href={`/api/v1/orgs/${orgId}/exports/${item.id}/download`}
                    className={buttonClass("secondary")}
                    aria-label={t("exports.downloadOf", { date: when(item.created_at) })}
                  >
                    <Download aria-hidden className="size-4" />
                    {t("exports.download")}
                  </a>
                )}
              </Row>
            ))}
          </Rows>
        </Card>
      </div>
    </>
  );
}
