import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useParams, useSearch } from "@tanstack/react-router";
import { ChevronLeft, Download, ImageIcon, Link2, RefreshCw, Sparkles, Star } from "lucide-react";
import { type ReactNode, useState } from "react";
import { useTranslation } from "react-i18next";

import { Menu } from "../../components/Menu";
import { Alert, Button, buttonClass, Spinner } from "../../components/ui";
import { api, type Schemas, unwrap } from "../../lib/api/client";
import { errorMessage } from "../../lib/errors";
import { formatBytes, formatCaptureTime, formatDateTime, formatDuration } from "../../lib/format";
import { usePolicies } from "../../lib/policies";
import { type Organization, useOrganization } from "../../lib/session";
import { searchParams } from "../search/search";
import { ShareDialog } from "../sharing/ShareDialog";
import { type AssetDetail, assetOptions, isVideo, POLL_MS } from "./assets";
import { AssetState } from "./AssetState";
import { CaptionCard } from "./CaptionCard";
import { type FileParams, libraryParams } from "./listing";
import { NeighborLinks } from "./Neighbors";
import { OrganizeCard } from "./OrganizeCard";
import { PanelSection } from "./PanelSection";
import { VideoView } from "./VideoView";

type Description = Schemas["DescriptionOut"];

const ROUTE = "/app/$orgSlug/assets/$assetId";

/** One asset with its preview, metadata and AI description. */
export function AssetPage() {
  const { t } = useTranslation();
  const { orgSlug, assetId } = useParams({ from: ROUTE });
  const listing = useSearch({ from: ROUTE });
  const { organization, isPending } = useOrganization(orgSlug);
  if (isPending) return <Spinner label={t("common.loading")} />;
  if (!organization) return <Alert>{t("errors.not_found")}</Alert>;
  return <AssetView organization={organization} assetId={assetId} listing={listing} />;
}

/** Load the asset and show it while it changes. */
function AssetView({
  organization,
  assetId,
  listing,
}: {
  organization: Organization;
  assetId: string;
  listing: FileParams;
}) {
  const { t } = useTranslation();
  const asset = useQuery({
    ...assetOptions(organization.id, assetId),
    refetchInterval: (query) => (query.state.data?.status === "pending" ? POLL_MS : false),
  });
  if (asset.isPending) return <Spinner label={t("common.loading")} />;
  if (asset.isError) {
    return (
      <>
        <FileBar organization={organization} listing={listing} />
        <div className="p-4 md:p-8">
          <Alert>{errorMessage(asset.error, t)}</Alert>
        </div>
      </>
    );
  }
  return (
    <AssetContent
      key={assetId}
      organization={organization}
      asset={asset.data}
      listing={listing}
      onReload={async () => (await asset.refetch()).data}
    />
  );
}

/** Link back to the list that the file was opened from. */
function BackToList({
  organization,
  listing,
}: {
  organization: Organization;
  listing: FileParams;
}) {
  const { t } = useTranslation();
  const params = { orgSlug: organization.slug };
  const look = {
    "aria-label": t(`asset.back.${listing.in ?? "library"}`),
    className:
      "flex size-9 shrink-0 items-center justify-center rounded-lg text-body hover:bg-hover hover:text-ink",
    children: <ChevronLeft aria-hidden className="size-5" />,
  };
  const album = listing.album ?? "";
  switch (listing.in) {
    case undefined:
      return (
        <Link
          {...look}
          to="/app/$orgSlug/library"
          params={params}
          search={libraryParams({ ...listing })}
        />
      );
    case "search":
      return (
        <Link
          {...look}
          to="/app/$orgSlug/search"
          params={params}
          search={searchParams({ ...listing })}
        />
      );
    case "favorites":
      return <Link {...look} to="/app/$orgSlug/favorites" params={params} />;
    case "collection":
      return (
        <Link
          {...look}
          to="/app/$orgSlug/collections/$collectionId"
          params={{ ...params, collectionId: album }}
        />
      );
    case "event":
      return (
        <Link {...look} to="/app/$orgSlug/events/$eventId" params={{ ...params, eventId: album }} />
      );
    case "person":
      return (
        <Link
          {...look}
          to="/app/$orgSlug/people/$personId"
          params={{ ...params, personId: album }}
        />
      );
  }
}

/** Bar with the way back, the name of the file and its actions. */
function FileBar({
  organization,
  listing,
  name,
  children,
}: {
  organization: Organization;
  listing: FileParams;
  name?: string;
  children?: ReactNode;
}) {
  return (
    <div className="sticky top-0 z-20 flex flex-wrap items-center gap-x-3 gap-y-2 border-b border-line bg-panel px-3 py-3 md:rounded-t-2xl md:px-5">
      <BackToList organization={organization} listing={listing} />
      <h1 className="min-w-0 flex-1 truncate text-section text-ink max-sm:basis-2/3" title={name}>
        {name}
      </h1>
      <div className="flex flex-wrap items-center gap-2">{children}</div>
    </div>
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
      <Star aria-hidden className={`size-4 ${on ? "fill-current" : ""}`} />
      <span className="max-sm:sr-only">{t("favorites.favorite")}</span>
    </Button>
  );
}

/** Header actions, preview, details and description of a loaded asset. */
function AssetContent({
  organization,
  asset,
  listing,
  onReload,
}: {
  organization: Organization;
  asset: AssetDetail;
  listing: FileParams;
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
  const arrows = <NeighborLinks organization={organization} assetId={asset.id} listing={listing} />;

  return (
    <>
      <FileBar organization={organization} listing={listing} name={asset.name}>
        <FavoriteButton organization={organization} asset={asset} />
        {organization.role !== "viewer" && policies.data?.sharing_enabled && (
          <Button
            variant="secondary"
            onClick={() => {
              setSharing(true);
            }}
          >
            <Link2 aria-hidden className="size-4" />
            <span className="max-sm:sr-only">{t("sharing.share")}</span>
          </Button>
        )}
        {asset.download_allowed && asset.status !== "missing" && (
          <a
            href={`/api/v1/orgs/${organization.id}/assets/${asset.id}/download`}
            className={buttonClass()}
          >
            <Download aria-hidden className="size-4" />
            {t("library.download")}
          </a>
        )}
        {canReindex && (
          <Menu
            label={t("common.more")}
            items={[
              {
                key: "reindex",
                label: t("asset.reindex"),
                icon: <RefreshCw aria-hidden className="size-4" />,
                onSelect: () => {
                  reindex.mutate();
                },
              },
            ]}
          />
        )}
      </FileBar>
      <div className="flex flex-1 max-lg:flex-col">
        <div className="min-w-0 flex-1 space-y-4 bg-soft p-4 md:rounded-bl-2xl md:p-6">
          {notice && <Alert tone="success">{notice}</Alert>}
          {reindex.isError && <Alert>{errorMessage(reindex.error, t)}</Alert>}
          {asset.status === "failed" && (
            <Alert>
              {t(`errors.${asset.error_code ?? "index_failed"}`, {
                defaultValue: t("errors.index_failed"),
              })}
            </Alert>
          )}
          {isVideo(asset) ? (
            <VideoView
              organization={organization}
              asset={asset}
              start={listing.t}
              arrows={arrows}
            />
          ) : (
            <Preview asset={asset} arrows={arrows} />
          )}
        </div>
        <aside
          aria-label={t("asset.information")}
          className="border-line max-lg:border-t lg:w-84 lg:shrink-0 lg:border-l"
        >
          <CaptionCard organization={organization} asset={asset} onReload={onReload} />
          <OrganizeCard organization={organization} asset={asset} />
          <DescriptionCard description={asset.description} pending={asset.status === "pending"} />
          <Details asset={asset} />
        </aside>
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
function Preview({ asset, arrows }: { asset: AssetDetail; arrows: ReactNode }) {
  const { t } = useTranslation();
  if (asset.preview_url) {
    return (
      <div className="relative flex justify-center lg:sticky lg:top-22 lg:px-14">
        {arrows}
        <img
          src={asset.preview_url}
          alt={t("asset.previewOf", { name: asset.name })}
          className="max-h-[80vh] max-w-full rounded-lg object-contain"
        />
      </div>
    );
  }
  const message = asset.status === "pending" ? t("asset.previewPending") : t("asset.noPreview");
  return (
    <div className="relative lg:px-14">
      {arrows}
      <div className="flex aspect-video flex-col items-center justify-center gap-2 rounded-lg bg-soft text-sm text-muted">
        <ImageIcon aria-hidden className="size-6" />
        {message}
      </div>
    </div>
  );
}

/** Term and value of one detail row. */
function Row({ term, children }: { term: string; children: ReactNode }) {
  return (
    <div className="flex items-baseline justify-between gap-4 py-1.5">
      <dt className="text-muted">{term}</dt>
      <dd className="min-w-0 text-right text-ink">{children}</dd>
    </div>
  );
}

/** File and picture metadata of the asset. */
function Details({ asset }: { asset: AssetDetail }) {
  const { t, i18n } = useTranslation();
  const locale = i18n.language;
  return (
    <PanelSection title={t("asset.details")}>
      <dl className="text-sm">
        <Row term={t("library.status")}>
          <AssetState asset={asset} />
        </Row>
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
            {[asset.video.video_codec, asset.video.audio_codec].filter(Boolean).join(" · ")}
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
    </PanelSection>
  );
}

/** Labelled list of short values, such as tags. */
function Chips({ label, values }: { label: string; values: string[] }) {
  if (values.length === 0) return null;
  return (
    <div className="space-y-1">
      <h3 className="text-xs text-muted">{label}</h3>
      <ul className="flex flex-wrap gap-1">
        {values.map((value, index) => (
          <li
            key={`${String(index)}-${value}`}
            className="rounded-md border border-line px-2 py-0.5 text-xs text-body"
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
      <PanelSection title={t("asset.description")}>
        <p className="text-sm text-muted">
          {pending ? t("asset.descriptionPending") : t("asset.noDescription")}
        </p>
      </PanelSection>
    );
  }
  return (
    <PanelSection title={t("asset.description")}>
      <div className="space-y-4 text-sm">
        <p className="whitespace-pre-line text-ink">{description.description}</p>
        <Chips label={t("asset.tags")} values={description.tags} />
        <Chips label={t("asset.objects")} values={description.objects} />
        {description.setting && (
          <div className="space-y-1">
            <h3 className="text-xs text-muted">{t("asset.setting")}</h3>
            <p>{description.setting}</p>
          </div>
        )}
        <Chips label={t("asset.visibleText")} values={description.visible_text} />
        <Chips label={t("asset.uncertainty")} values={description.uncertainty} />
        <p className="flex items-start gap-1.5 text-xs text-muted">
          <Sparkles aria-hidden className="mt-0.5 size-3 shrink-0" />
          {t("asset.aiGenerated", { provider: description.provider, model: description.model })}
        </p>
      </div>
    </PanelSection>
  );
}
