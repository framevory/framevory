import { useQuery } from "@tanstack/react-query";
import { Film } from "lucide-react";
import { useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import { Alert, Card, Spinner } from "../../components/ui";
import { api, unwrap } from "../../lib/api/client";
import { errorMessage } from "../../lib/errors";
import { formatDuration } from "../../lib/format";
import type { Organization } from "../../lib/session";
import type { AssetDetail, Segment } from "./assets";

const MS_PER_SECOND = 1000;

/** Return the segment that contains a time, if any. */
function current(segments: Segment[], timeMs: number): Segment | undefined {
  return segments.find((segment) => segment.start_ms <= timeMs && timeMs < segment.end_ms);
}

/** The preview video with its scenes and transcript; both lists move the player. */
export function VideoView({
  organization,
  asset,
  start,
}: {
  organization: Organization;
  asset: AssetDetail;
  start?: number;
}) {
  const { t } = useTranslation();
  const player = useRef<HTMLVideoElement>(null);
  const [timeMs, setTimeMs] = useState((start ?? 0) * MS_PER_SECOND);
  const segments = useQuery({
    queryKey: ["segments", organization.id, asset.id, asset.indexed_at],
    queryFn: ({ signal }) =>
      unwrap(
        api.GET("/api/v1/orgs/{org_id}/assets/{asset_id}/segments", {
          params: { path: { org_id: organization.id, asset_id: asset.id } },
          signal,
        }),
      ),
    enabled: asset.status === "ready",
  });
  const scenes = segments.data?.filter((segment) => segment.kind === "scene") ?? [];
  const speech = segments.data?.filter((segment) => segment.kind === "speech") ?? [];
  const scene = current(scenes, timeMs);

  const seek = (segment: Segment) => {
    setTimeMs(segment.start_ms);
    const video = player.current;
    if (!video) return;
    video.currentTime = segment.start_ms / MS_PER_SECOND;
    void video.play().catch(() => undefined);
  };

  return (
    <div className="space-y-4">
      {asset.proxy_url ? (
        <video
          ref={player}
          src={asset.proxy_url}
          poster={asset.preview_url ?? undefined}
          controls
          preload="metadata"
          aria-label={t("asset.previewOf", { name: asset.name })}
          className="max-h-[75vh] w-full rounded-lg bg-black"
          onLoadedMetadata={(event) => {
            if (start !== undefined) event.currentTarget.currentTime = start;
          }}
          onTimeUpdate={(event) => {
            setTimeMs(Math.floor(event.currentTarget.currentTime * MS_PER_SECOND));
          }}
        />
      ) : (
        <NoPlayer asset={asset} />
      )}
      {segments.isPending && asset.status === "ready" && <Spinner label={t("common.loading")} />}
      {segments.isError && <Alert>{errorMessage(segments.error, t)}</Alert>}
      {scenes.length > 0 && (
        <Card title={t("video.scenes")}>
          <ol className="flex gap-2 overflow-x-auto pb-2">
            {scenes.map((item, index) => {
              const active = item.id === scene?.id;
              return (
                <li key={item.id} className="w-32 shrink-0">
                  <button
                    type="button"
                    aria-current={active ? "true" : undefined}
                    aria-label={t("video.playScene", {
                      number: index + 1,
                      time: formatDuration(item.start_ms),
                    })}
                    onClick={() => {
                      seek(item);
                    }}
                    disabled={!asset.proxy_url}
                    className={`block w-full rounded-md p-1 text-left focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-indigo-600 enabled:hover:bg-neutral-100 dark:enabled:hover:bg-neutral-800 ${active ? "ring-2 ring-indigo-600" : ""}`}
                  >
                    <span className="flex aspect-video items-center justify-center overflow-hidden rounded bg-neutral-100 dark:bg-neutral-800">
                      {item.keyframe_url ? (
                        <img
                          src={item.keyframe_url}
                          alt=""
                          loading="lazy"
                          decoding="async"
                          className="size-full object-cover"
                        />
                      ) : (
                        <Film aria-hidden className="size-6 text-neutral-400" />
                      )}
                    </span>
                    <span className="mt-1 block text-xs tabular-nums text-neutral-600 dark:text-neutral-300">
                      {formatDuration(item.start_ms)}–{formatDuration(item.end_ms)}
                    </span>
                  </button>
                </li>
              );
            })}
          </ol>
          {scene?.description && (
            <p className="mt-2 flex gap-2 text-sm text-neutral-700 dark:text-neutral-200">
              <span className="font-medium tabular-nums">{formatDuration(scene.start_ms)}</span>
              <span className="whitespace-pre-line">{scene.description}</span>
            </p>
          )}
        </Card>
      )}
      {asset.status === "ready" && asset.video && (
        <Transcript
          video={asset.video}
          speech={speech}
          active={current(speech, timeMs)?.id}
          canSeek={asset.proxy_url !== null}
          onSeek={seek}
        />
      )}
    </div>
  );
}

/** The poster of a video that has no playable preview, with the reason. */
function NoPlayer({ asset }: { asset: AssetDetail }) {
  const { t } = useTranslation();
  const message =
    asset.status === "pending"
      ? t("asset.previewPending")
      : asset.video?.proxy_error
        ? t("video.proxyFailed")
        : t("video.noProxy");
  return (
    <div className="space-y-2">
      {asset.preview_url ? (
        <div className="flex justify-center rounded-lg bg-neutral-100 p-2 dark:bg-neutral-900">
          <img
            src={asset.preview_url}
            alt={t("asset.previewOf", { name: asset.name })}
            className="max-h-[75vh] max-w-full object-contain"
          />
        </div>
      ) : (
        <div className="flex aspect-video items-center justify-center rounded-lg bg-neutral-100 dark:bg-neutral-900">
          <Film aria-hidden className="size-10 text-neutral-400" />
        </div>
      )}
      <p className="text-sm text-neutral-500">{message}</p>
    </div>
  );
}

/** Timed speech of a video; a line moves the player to where it is said. */
function Transcript({
  video,
  speech,
  active,
  canSeek,
  onSeek,
}: {
  video: NonNullable<AssetDetail["video"]>;
  speech: Segment[];
  active: string | undefined;
  canSeek: boolean;
  onSeek: (segment: Segment) => void;
}) {
  const { t } = useTranslation();
  const status = video.transcript_status;
  const message =
    status === "done" && speech.length === 0
      ? t("video.noSpeech")
      : t(`video.transcript.${status}`);
  return (
    <Card title={t("video.transcriptTitle")}>
      {speech.length === 0 ? (
        <p className="text-sm text-neutral-500">{message}</p>
      ) : (
        <>
          <ol className="max-h-80 space-y-1 overflow-y-auto text-sm">
            {speech.map((item) => (
              <li key={item.id}>
                <button
                  type="button"
                  aria-current={item.id === active ? "true" : undefined}
                  disabled={!canSeek}
                  onClick={() => {
                    onSeek(item);
                  }}
                  className={`flex w-full gap-3 rounded-md px-2 py-1 text-left focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-indigo-600 enabled:hover:bg-neutral-100 dark:enabled:hover:bg-neutral-800 ${item.id === active ? "bg-indigo-50 dark:bg-indigo-950" : ""}`}
                >
                  <span className="shrink-0 font-medium tabular-nums text-indigo-700 dark:text-indigo-300">
                    {formatDuration(item.start_ms)}
                  </span>
                  <span className="whitespace-pre-line">{item.text}</span>
                </button>
              </li>
            ))}
          </ol>
          <p className="mt-3 border-t border-neutral-200 pt-3 text-xs text-neutral-500 dark:border-neutral-800">
            {t("asset.aiGenerated", {
              provider: video.transcript_provider ?? "—",
              model: video.transcript_model ?? "—",
            })}
          </p>
        </>
      )}
    </Card>
  );
}
