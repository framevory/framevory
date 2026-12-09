import { useInfiniteQuery, useMutation, useQuery } from "@tanstack/react-query";
import { Download, ImageIcon, Link2Off, LockKeyhole } from "lucide-react";
import { type ReactNode, useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import { AboutLine } from "../../components/AboutLine";
import { Dialog } from "../../components/Dialog";
import { Alert, Button, Card, Field, Input, Spinner } from "../../components/ui";
import { api, ApiProblem, type Schemas, unwrap } from "../../lib/api/client";
import { errorMessage } from "../../lib/errors";
import { clearFragment } from "../../lib/fragment";
import { formatDateTime } from "../../lib/format";
import { AssetGrid } from "../library/AssetGrid";

type PublicShare = Schemas["PublicShareOut"];
type PublicAsset = Schemas["PublicAssetOut"];

const PASSWORD_CODES = new Set([
  "share_password_required",
  "share_password_invalid",
  "rate_limited",
]);
const LOST_CODES = new Set(["share_unavailable", "share_session_required"]);
const PAGE_SIZE = 60;

/** Return the code of an API problem, if the error is one. */
function codeOf(error: unknown): string | undefined {
  return error instanceof ApiProblem ? error.code : undefined;
}

/** Page frame for visitors without an account. */
function PublicLayout({ children }: { children: ReactNode }) {
  const { t } = useTranslation();
  return (
    <div className="min-h-screen bg-neutral-50 text-neutral-900 dark:bg-neutral-950 dark:text-neutral-100">
      <header className="border-b border-neutral-200 bg-white px-4 py-3 sm:px-6 dark:border-neutral-800 dark:bg-neutral-900">
        <p className="text-lg font-semibold tracking-tight">{t("app.name")}</p>
      </header>
      <main className="mx-auto max-w-7xl p-4 sm:p-6">{children}</main>
      <footer className="mx-auto max-w-7xl px-4 pb-6 sm:px-6">
        <AboutLine />
      </footer>
    </div>
  );
}

/** Note for a link that cannot be shown. */
function Unavailable({ message }: { message: string }) {
  const { t } = useTranslation();
  return (
    <Card>
      <div className="flex flex-col items-center gap-3 py-10 text-center">
        <Link2Off aria-hidden className="size-10 text-neutral-400" />
        <h1 className="text-lg font-semibold">{t("publicShare.unavailableTitle")}</h1>
        <p className="max-w-md text-sm text-neutral-600 dark:text-neutral-300">{message}</p>
      </div>
    </Card>
  );
}

/** Note for a link that stopped working, also while it was open. */
function Lost({ error }: { error: unknown }) {
  const { t } = useTranslation();
  return (
    <Unavailable
      message={
        codeOf(error) === "share_session_required"
          ? t("publicShare.openAgain")
          : errorMessage(error, t)
      }
    />
  );
}

/** Shared assets opened from a link; the token travels in the fragment only. */
export function SharePage() {
  const { t } = useTranslation();
  const [token] = useState(() => globalThis.location.hash.replace(/^#/, "") || undefined);
  const [closed, setClosed] = useState(false);
  const [needsPassword, setNeedsPassword] = useState(false);
  const started = useRef(false);
  const open = useMutation({
    mutationFn: (password?: string) =>
      unwrap(
        api.POST("/api/v1/public/shares/session", {
          body: { token: token ?? "", password: password ?? null },
        }),
      ),
    onError: (error) => {
      if (PASSWORD_CODES.has(codeOf(error) ?? "")) setNeedsPassword(true);
    },
  });
  const { mutate } = open;

  useEffect(() => {
    if (!token || started.current) return;
    started.current = true;
    clearFragment();
    mutate(undefined);
  }, [token, mutate]);

  const current = useQuery({
    queryKey: ["public-share"],
    queryFn: ({ signal }) => unwrap(api.GET("/api/v1/public/shares/current", { signal })),
    enabled: !closed && (!token || open.isSuccess),
    retry: false,
  });

  const failure = token && open.isError ? open.error : undefined;
  const failureCode = codeOf(failure);
  let content: ReactNode;
  if (closed) content = <Unavailable message={t("publicShare.closed")} />;
  else if (failure && !PASSWORD_CODES.has(failureCode ?? "")) {
    content = <Unavailable message={errorMessage(failure, t)} />;
  } else if (needsPassword && !open.isSuccess) {
    content = (
      <PasswordForm
        error={failureCode && failureCode !== "share_password_required" ? failure : undefined}
        busy={open.isPending}
        onSubmit={(password) => {
          open.mutate(password);
        }}
      />
    );
  } else if (current.isError && (!current.data || LOST_CODES.has(codeOf(current.error) ?? ""))) {
    content = <Lost error={current.error} />;
  } else if (current.data) {
    content = (
      <Gallery
        share={current.data}
        onClose={() => {
          setClosed(true);
        }}
      />
    );
  } else {
    content = <Spinner label={t("publicShare.opening")} />;
  }
  return <PublicLayout>{content}</PublicLayout>;
}

/** Password prompt of a protected link. */
function PasswordForm({
  error,
  busy,
  onSubmit,
}: {
  error: unknown;
  busy: boolean;
  onSubmit: (password: string) => void;
}) {
  const { t } = useTranslation();
  const [password, setPassword] = useState("");
  return (
    <div className="mx-auto max-w-md">
      <Card>
        <form
          className="space-y-4"
          onSubmit={(event) => {
            event.preventDefault();
            if (password) onSubmit(password);
          }}
        >
          <div className="flex items-center gap-2">
            <LockKeyhole aria-hidden className="size-5 text-neutral-500" />
            <h1 className="text-lg font-semibold">{t("publicShare.passwordTitle")}</h1>
          </div>
          <p className="text-sm text-neutral-600 dark:text-neutral-300">
            {t("publicShare.passwordIntro")}
          </p>
          <Field label={t("fields.password")}>
            {(id) => (
              <Input
                id={id}
                type="password"
                autoComplete="off"
                autoFocus
                value={password}
                onChange={(event) => {
                  setPassword(event.target.value);
                }}
              />
            )}
          </Field>
          {error !== undefined && <Alert>{errorMessage(error, t)}</Alert>}
          <Button type="submit" busy={busy} className="w-full">
            {t("publicShare.open")}
          </Button>
        </form>
      </Card>
    </div>
  );
}

/** One shared asset that opens a larger view. */
function PublicTile({
  asset,
  focusable,
  onOpen,
}: {
  asset: PublicAsset;
  focusable: boolean;
  onOpen: () => void;
}) {
  const { t } = useTranslation();
  return (
    <div className="h-full rounded-lg bg-white p-2 shadow-sm ring-1 ring-neutral-200 dark:bg-neutral-900 dark:ring-neutral-800">
      <button
        type="button"
        tabIndex={focusable ? 0 : -1}
        data-grid-focus
        aria-label={t("publicShare.view", { name: asset.name })}
        onClick={onOpen}
        className="block w-full rounded-md text-left focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-indigo-600"
      >
        <span className="flex aspect-square items-center justify-center overflow-hidden rounded-md bg-neutral-100 dark:bg-neutral-800">
          {asset.thumbnail_url ? (
            <img
              src={asset.thumbnail_url}
              alt=""
              loading="lazy"
              decoding="async"
              className="size-full object-cover"
            />
          ) : (
            <ImageIcon aria-hidden className="size-8 text-neutral-400" />
          )}
        </span>
        <span className="mt-2 block truncate px-1 text-sm font-medium">{asset.name}</span>
      </button>
    </div>
  );
}

/** Name, expiry and assets of an opened link. */
function Gallery({ share, onClose }: { share: PublicShare; onClose: () => void }) {
  const { t, i18n } = useTranslation();
  const [shown, setShown] = useState<PublicAsset>();
  const assets = useInfiniteQuery({
    queryKey: ["public-share", "assets"],
    initialPageParam: undefined as string | undefined,
    queryFn: ({ pageParam, signal }) =>
      unwrap(
        api.GET("/api/v1/public/shares/current/assets", {
          params: { query: { limit: PAGE_SIZE, cursor: pageParam } },
          signal,
        }),
      ),
    getNextPageParam: (page) => page.next_cursor ?? undefined,
    retry: false,
  });
  const forget = useMutation({
    mutationFn: () => unwrap(api.DELETE("/api/v1/public/shares/session")),
    onSuccess: onClose,
  });
  const items = assets.data?.pages.flatMap((page) => page.items) ?? [];
  if (assets.isError && LOST_CODES.has(codeOf(assets.error) ?? "")) {
    return <Lost error={assets.error} />;
  }
  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="space-y-1">
          <p className="text-sm text-neutral-500">{t(`publicShare.kinds.${share.target_type}`)}</p>
          <h1 className="text-2xl font-semibold tracking-tight">{share.name}</h1>
          <p className="text-sm text-neutral-600 dark:text-neutral-300">
            {t("publicShare.expires", { date: formatDateTime(share.expires_at, i18n.language) })}
          </p>
        </div>
        <Button
          variant="secondary"
          busy={forget.isPending}
          onClick={() => {
            forget.mutate();
          }}
        >
          {t("publicShare.forget")}
        </Button>
      </div>
      {assets.isPending && <Spinner label={t("common.loading")} />}
      {assets.isError && <Alert>{errorMessage(assets.error, t)}</Alert>}
      {assets.data && items.length === 0 && (
        <Card>
          <p className="text-sm text-neutral-600 dark:text-neutral-300">{t("publicShare.empty")}</p>
        </Card>
      )}
      {items.length > 0 && (
        <AssetGrid
          items={items}
          label={share.name}
          hasMore={assets.hasNextPage}
          loadingMore={assets.isFetchingNextPage}
          onLoadMore={() => void assets.fetchNextPage({ cancelRefetch: false })}
          renderItem={(asset, focusable) => (
            <PublicTile
              asset={asset}
              focusable={focusable}
              onOpen={() => {
                setShown(asset);
              }}
            />
          )}
        />
      )}
      {shown && (
        <Dialog
          title={shown.name}
          size="xl"
          onClose={() => {
            setShown(undefined);
          }}
        >
          <div className="space-y-4">
            <div className="flex justify-center rounded-lg bg-neutral-100 p-2 dark:bg-neutral-800">
              {shown.proxy_url ? (
                <video
                  src={shown.proxy_url}
                  poster={shown.preview_url ?? undefined}
                  controls
                  preload="metadata"
                  aria-label={t("asset.previewOf", { name: shown.name })}
                  className="max-h-[70vh] max-w-full"
                />
              ) : (shown.preview_url ?? shown.thumbnail_url) ? (
                <img
                  src={shown.preview_url ?? shown.thumbnail_url ?? ""}
                  alt={t("asset.previewOf", { name: shown.name })}
                  className="max-h-[70vh] max-w-full object-contain"
                />
              ) : (
                <p className="p-10 text-sm text-neutral-500">{t("asset.noPreview")}</p>
              )}
            </div>
            {shown.download_url && (
              <a
                href={shown.download_url}
                className="inline-flex items-center gap-2 rounded-md bg-indigo-600 px-3 py-2 text-sm font-semibold text-white shadow-sm hover:bg-indigo-500 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-indigo-600"
              >
                <Download aria-hidden className="size-4" />
                {t("library.download")}
              </a>
            )}
          </div>
        </Dialog>
      )}
      <p className="text-xs text-neutral-500">{t("publicShare.footer")}</p>
    </div>
  );
}
