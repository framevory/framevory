import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useParams, useSearch } from "@tanstack/react-router";
import { ArrowLeft, Download, ImageIcon, RefreshCw, Share2, Sparkles, Star } from "lucide-react";
import { type ReactNode, useState } from "react";
import { useTranslation } from "react-i18next";

import { Alert, Button, Card, PageHeader, Spinner } from "../../components/ui";
import { api, type Schemas, unwrap } from "../../lib/api/client";
import { errorMessage } from "../../lib/errors";
import { formatBytes, formatCaptureTime, formatDateTime, formatDuration } from "../../lib/format";
import { usePolicies } from "../../lib/policies";
import { type Organization, useOrganization } from "../../lib/session";
import { ShareDialog } from "../sharing/ShareDialog";
import { type AssetDetail, isVideo, POLL_MS } from "./assets";
import { CaptionCard } from "./CaptionCard";
import { OrganizeCard } from "./OrganizeCard";
import { VideoView } from "./VideoView";

type Description = Schemas["DescriptionOut"];

const ROUTE = "/app/$orgSlug/assets/$assetId";

/** One asset with its preview, metadata and AI description. */
export function AssetPage() {
  const { t } = useTranslation();
  const { orgSlug, assetId } = useParams({ from: ROUTE });
  const { t: start } = useSearch({ from: ROUTE });
  const { organization, isPending } = useOrganization(orgSlug);
  if (isPending) return <Spinner label={t("common.loading")} />;
  if (!organization) return <Alert>{t("errors.not_found")}</Alert>;
  return <AssetView organization={organization} assetId={assetId} start={start} />;
}

/** Load the asset and show it while it changes. */
function AssetView({
  organization,
  assetId,
  start,
}: {
  organization: Organization;
  assetId: string;
  start?: number;
}) {
  const { t } = useTranslation();
  const asset = useQuery({
    queryKey: ["asset", organization.id, assetId],
    queryFn: ({ signal }) =>
      unwrap(
        api.GET("/api/v1/orgs/{org_id}/assets/{asset_id}", {
          params: { path: { org_id: organization.id, asset_id: assetId } },
          signal,
        }),
      ),
    refetchInterval: (query) => (query.state.data?.status === "pending" ? POLL_MS : false),
  });
  const back = (
    <Link
      to="/app/$orgSlug/library"
      params={{ orgSlug: organization.slug }}
      className="mb-4 inline-flex items-center gap-1 text-sm text-indigo-600 hover:underline dark:text-indigo-400"
    >
      <ArrowLeft aria-hidden className="size-4" />
      {t("asset.back")}
    </Link>
  );
  if (asset.isPending) return <Spinner label={t("common.loading")} />;
  if (asset.isError) {
    return (
      <>
        {back}
        <Alert>{errorMessage(asset.error, t)}</Alert>
      </>
    );
  }
  return (
    <>
      {back}
      <AssetContent
        organization={organization}
        asset={asset.data}
        start={start}
        onReload={async () => (await asset.refetch()).data}
      />
    </>
  );
}

/** Toggle that keeps the asset among the member's favorites. */
function FavoriteButton({
  organization,
  asset,
}: {
  organization: Organization;
  asset: AssetDetail;
}) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const favorite = useMutation({
    mutationFn: (on: boolean) => {
      const path = { params: { path: { org_id: organization.id, asset_id: asset.id } } };
      const url = "/api/v1/orgs/{org_id}/favorites/{asset_id}" as const;
      return unwrap(on ? api.PUT(url, path) : api.DELETE(url, path));
    },
    onSettled: async () => {
      await queryClient.invalidateQueries({ queryKey: ["asset", organization.id, asset.id] });
      await queryClient.invalidateQueries({ queryKey: ["assets", organization.id, "favorites"] });
      await queryClient.invalidateQueries({ queryKey: ["home", organization.id] });
    },
  });
  const on = favorite.isPending ? favorite.variables : asset.favorite;
  return (
    <Button
      variant="secondary"
      aria-pressed={on}
      onClick={() => {
        favorite.mutate(!on);
      }}
    >
      <Star aria-hidden className={`size-4 ${on ? "fill-amber-400 text-amber-500" : ""}`} />
      {t("favorites.favorite")}
    </Button>
  );
}

/** Header actions, preview, details and description of a loaded asset. */
function AssetContent({
  organization,
  asset,
  start,
  onReload,
}: {
  organization: Organization;
  asset: AssetDetail;
  start?: number;
  onReload: () => Promise<AssetDetail | undefined>;
}) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const policies = usePolicies(organization.id);
  const [notice, setNotice] = useState<string>();
  const [sharing, setSharing] = useState(false);
  const reindex = useMutation({
    mutationFn: () =>
      unwrap(
        api.POST("/api/v1/orgs/{org_id}/assets/{asset_id}/reindex", {
          params: { path: { org_id: organization.id, asset_id: asset.id } },
        }),
      ),
    onMutate: () => {
      setNotice(undefined);
    },
    onSuccess: () => {
      setNotice(t("asset.reindexQueued"));
    },
    onSettled: async () => {
      await queryClient.invalidateQueries({ queryKey: ["asset", organization.id, asset.id] });
      await queryClient.invalidateQueries({ queryKey: ["assets", organization.id] });
    },
  });
  const canReindex =
    organization.role !== "viewer" && asset.status !== "missing" && asset.status !== "deleted";

  return (
    <>
      <PageHeader
        title={asset.name}
        actions={
          <div className="flex flex-wrap gap-2">
            <FavoriteButton organization={organization} asset={asset} />
            {organization.role !== "viewer" && policies.data?.sharing_enabled && (
              <Button
                variant="secondary"
                onClick={() => {
                  setSharing(true);
                }}
              >
                <Share2 aria-hidden className="size-4" />
                {t("sharing.share")}
              </Button>
            )}
            {asset.download_allowed && asset.status !== "missing" && (
              <a
                href={`/api/v1/orgs/${organization.id}/assets/${asset.id}/download`}
                className="inline-flex items-center gap-2 rounded-md bg-white px-3 py-2 text-sm font-semibold shadow-sm ring-1 ring-inset ring-neutral-300 hover:bg-neutral-50 dark:bg-neutral-800 dark:ring-neutral-600 dark:hover:bg-neutral-700"
              >
                <Download aria-hidden className="size-4" />
                {t("library.download")}
              </a>
            )}
            {canReindex && (
              <Button
                variant="secondary"
                busy={reindex.isPending}
                onClick={() => {
                  reindex.mutate();
                }}
              >
                <RefreshCw aria-hidden className="size-4" />
                {t("asset.reindex")}
              </Button>
            )}
          </div>
        }
      />
      <div className="space-y-4">
        {notice && <Alert tone="success">{notice}</Alert>}
        {reindex.isError && <Alert>{errorMessage(reindex.error, t)}</Alert>}
        {asset.status === "failed" && (
          <Alert>
            {t(`errors.${asset.error_code ?? "index_failed"}`, {
              defaultValue: t("errors.index_failed"),
            })}
          </Alert>
        )}
        <div className="grid gap-6 lg:grid-cols-3">
          <div className="lg:col-span-2">
            {isVideo(asset) ? (
              <VideoView organization={organization} asset={asset} start={start} />
            ) : (
              <Preview asset={asset} />
            )}
          </div>
          <div className="space-y-6">
            <CaptionCard organization={organization} asset={asset} onReload={onReload} />
            <Details asset={asset} />
            <OrganizeCard organization={organization} asset={asset} />
            <DescriptionCard description={asset.description} pending={asset.status === "pending"} />
          </div>
        </div>
      </div>
      {sharing && (
        <ShareDialog
          organization={organization}
          target={{ type: "asset", id: asset.id, name: asset.name }}
          onClose={() => {
            setSharing(false);
          }}
        />
      )}
    </>
  );
}

/** Large preview of the asset, or a note when there is none. */
function Preview({ asset }: { asset: AssetDetail }) {
  const { t } = useTranslation();
  if (asset.preview_url) {
    return (
      <div className="flex justify-center rounded-lg bg-neutral-100 p-2 dark:bg-neutral-900">
        <img
          src={asset.preview_url}
          alt={t("asset.previewOf", { name: asset.name })}
          className="max-h-[75vh] max-w-full object-contain"
        />
      </div>
    );
  }
  const message = asset.status === "pending" ? t("asset.previewPending") : t("asset.noPreview");
  return (
    <div className="flex aspect-video flex-col items-center justify-center gap-2 rounded-lg bg-neutral-100 text-sm text-neutral-500 dark:bg-neutral-900">
      <ImageIcon aria-hidden className="size-10 text-neutral-400" />
      {message}
    </div>
  );
}

/** Term and value of one detail row. */
function Row({ term, children }: { term: string; children: ReactNode }) {
  return (
    <div className="flex justify-between gap-4 py-2">
      <dt className="text-neutral-500">{term}</dt>
      <dd className="min-w-0 text-right">{children}</dd>
    </div>
  );
}

/** File and picture metadata of the asset. */
function Details({ asset }: { asset: AssetDetail }) {
  const { t, i18n } = useTranslation();
  const locale = i18n.language;
  return (
    <Card title={t("asset.details")}>
      <dl className="divide-y divide-neutral-200 text-sm dark:divide-neutral-800">
        <Row term={t("library.status")}>{t(`library.statuses.${asset.status}`)}</Row>
        <Row term={t("library.type")}>{asset.media_type ?? "—"}</Row>
        <Row term={t("library.size")}>
          <span className="tabular-nums">{formatBytes(asset.size, locale)}</span>
        </Row>
        {asset.width !== null && asset.height !== null && (
          <Row term={t("asset.dimensions")}>
            <span className="tabular-nums">
              {t("asset.dimensionsValue", { width: asset.width, height: asset.height })}
            </span>
          </Row>
        )}
        {asset.duration_ms !== null && (
          <Row term={t("asset.duration")}>
            <span className="tabular-nums">{formatDuration(asset.duration_ms)}</span>
          </Row>
        )}
        {asset.video && (
          <Row term={t("video.codecs")}>
            {[asset.video.container, asset.video.video_codec, asset.video.audio_codec]
              .filter(Boolean)
              .join(" · ")}
          </Row>
        )}
        {asset.captured_at && (
          <Row term={t("asset.captured")}>{formatCaptureTime(asset.captured_at, locale)}</Row>
        )}
        {asset.latitude !== null && asset.longitude !== null && (
          <Row term={t("asset.location")}>
            <span className="tabular-nums">
              {asset.latitude.toFixed(5)}, {asset.longitude.toFixed(5)}
            </span>
          </Row>
        )}
        <Row term={t("library.added")}>{formatDateTime(asset.created_at, locale)}</Row>
        {asset.indexed_at && (
          <Row term={t("asset.indexed")}>{formatDateTime(asset.indexed_at, locale)}</Row>
        )}
      </dl>
    </Card>
  );
}

/** Labelled list of short values, such as tags. */
function Chips({ label, values }: { label: string; values: string[] }) {
  if (values.length === 0) return null;
  return (
    <div className="space-y-1">
      <h3 className="text-xs font-medium uppercase text-neutral-500">{label}</h3>
      <ul className="flex flex-wrap gap-1">
        {values.map((value, index) => (
          <li
            key={`${String(index)}-${value}`}
            className="rounded-full bg-neutral-100 px-2 py-0.5 text-xs dark:bg-neutral-800"
          >
            {value}
          </li>
        ))}
      </ul>
    </div>
  );
}

/** The AI description of the asset, shown as plain text. */
function DescriptionCard({
  description,
  pending,
}: {
  description: Description | null;
  pending: boolean;
}) {
  const { t } = useTranslation();
  if (!description) {
    return (
      <Card title={t("asset.description")}>
        <p className="text-sm text-neutral-500">
          {pending ? t("asset.descriptionPending") : t("asset.noDescription")}
        </p>
      </Card>
    );
  }
  return (
    <Card title={t("asset.description")}>
      <div className="space-y-4 text-sm">
        <p className="whitespace-pre-line">{description.description}</p>
        <Chips label={t("asset.tags")} values={description.tags} />
        <Chips label={t("asset.objects")} values={description.objects} />
        {description.setting && (
          <div className="space-y-1">
            <h3 className="text-xs font-medium uppercase text-neutral-500">{t("asset.setting")}</h3>
            <p>{description.setting}</p>
          </div>
        )}
        <Chips label={t("asset.visibleText")} values={description.visible_text} />
        <Chips label={t("asset.uncertainty")} values={description.uncertainty} />
        <p className="flex items-start gap-1 border-t border-neutral-200 pt-3 text-xs text-neutral-500 dark:border-neutral-800">
          <Sparkles aria-hidden className="mt-0.5 size-3 shrink-0" />
          {t("asset.aiGenerated", { provider: description.provider, model: description.model })}
        </p>
      </div>
    </Card>
  );
}
