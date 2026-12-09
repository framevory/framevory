import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useParams } from "@tanstack/react-router";
import { ArrowLeft, CalendarDays, Check, Pencil, Share2, Trash2, X } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { Dialog } from "../../components/Dialog";
import { Alert, Button, EmptyState, PageHeader, Spinner } from "../../components/ui";
import { api, unwrap } from "../../lib/api/client";
import { errorMessage } from "../../lib/errors";
import { usePolicies } from "../../lib/policies";
import type { Organization } from "../../lib/session";
import { Badge } from "../library/Albums";
import { AssetFeed, PAGE_SIZE } from "../library/AssetFeed";
import { NameForm, type NameValues } from "../library/NameForm";
import { OrgPage } from "../library/OrgPage";
import { ShareDialog } from "../sharing/ShareDialog";
import { ConfirmEvent } from "./ConfirmEvent";
import { type Event, eventFacts } from "./events";

type Panel = "edit" | "confirm" | "share";

/** One event with its assets. */
export function EventPage() {
  const { orgSlug, eventId } = useParams({ from: "/app/$orgSlug/events/$eventId" });
  return (
    <OrgPage orgSlug={orgSlug}>
      {(organization) => <EventView organization={organization} eventId={eventId} />}
    </OrgPage>
  );
}

/** Load the event and show it, or the reason it is not shown. */
function EventView({ organization, eventId }: { organization: Organization; eventId: string }) {
  const { t } = useTranslation();
  const event = useQuery({
    queryKey: ["event", organization.id, eventId],
    queryFn: ({ signal }) =>
      unwrap(
        api.GET("/api/v1/orgs/{org_id}/events/{event_id}", {
          params: { path: { org_id: organization.id, event_id: eventId } },
          signal,
        }),
      ),
  });
  return (
    <>
      <Link
        to="/app/$orgSlug/events"
        params={{ orgSlug: organization.slug }}
        search={event.data?.status === "suggested" ? { status: "suggested" } : {}}
        className="mb-4 inline-flex items-center gap-1 text-sm text-indigo-600 hover:underline dark:text-indigo-400"
      >
        <ArrowLeft aria-hidden className="size-4" />
        {t("events.back")}
      </Link>
      {event.isPending && <Spinner label={t("common.loading")} />}
      {event.isError && <Alert>{errorMessage(event.error, t)}</Alert>}
      {event.data && <EventContent organization={organization} event={event.data} />}
    </>
  );
}

/** Header actions, dialogs and assets of a loaded event. */
function EventContent({ organization, event }: { organization: Organization; event: Event }) {
  const { t, i18n } = useTranslation();
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const policies = usePolicies(organization.id);
  const [panel, setPanel] = useState<Panel>();
  const close = () => {
    setPanel(undefined);
  };
  const editor = organization.role !== "viewer";
  const confirmed = event.status === "confirmed";
  const path = { org_id: organization.id, event_id: event.id };
  const refresh = async () => {
    await queryClient.invalidateQueries({ queryKey: ["event", organization.id] });
    await queryClient.invalidateQueries({ queryKey: ["events", organization.id] });
  };

  const update = useMutation({
    mutationFn: (body: NameValues) =>
      unwrap(api.PATCH("/api/v1/orgs/{org_id}/events/{event_id}", { params: { path }, body })),
    onSuccess: async () => {
      close();
      await refresh();
    },
  });
  const dismiss = useMutation({
    mutationFn: () =>
      unwrap(api.POST("/api/v1/orgs/{org_id}/events/{event_id}/dismiss", { params: { path } })),
    onSuccess: async () => {
      await refresh();
      await navigate({
        to: "/app/$orgSlug/events",
        params: { orgSlug: organization.slug },
        search: { status: "suggested" },
      });
    },
  });
  const remove = useMutation({
    mutationFn: () =>
      unwrap(api.DELETE("/api/v1/orgs/{org_id}/events/{event_id}", { params: { path } })),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["events", organization.id] });
      await navigate({ to: "/app/$orgSlug/events", params: { orgSlug: organization.slug } });
    },
  });
  const removeAsset = useMutation({
    mutationFn: (assetId: string) =>
      unwrap(
        api.DELETE("/api/v1/orgs/{org_id}/events/{event_id}/assets/{asset_id}", {
          params: { path: { ...path, asset_id: assetId } },
        }),
      ),
    onSettled: async () => {
      await queryClient.invalidateQueries({ queryKey: ["assets", organization.id] });
      await refresh();
    },
  });
  const failure = dismiss.error ?? remove.error ?? removeAsset.error;

  return (
    <>
      <PageHeader
        title={event.name}
        actions={
          <div className="flex flex-wrap gap-2">
            {editor && event.status === "suggested" && (
              <>
                <Button
                  onClick={() => {
                    setPanel("confirm");
                  }}
                >
                  <Check aria-hidden className="size-4" />
                  {t("events.confirm")}
                </Button>
                <Button
                  variant="secondary"
                  busy={dismiss.isPending}
                  onClick={() => {
                    dismiss.mutate();
                  }}
                >
                  <X aria-hidden className="size-4" />
                  {t("events.dismiss")}
                </Button>
              </>
            )}
            {editor && confirmed && policies.data?.sharing_enabled && (
              <Button
                variant="secondary"
                onClick={() => {
                  setPanel("share");
                }}
              >
                <Share2 aria-hidden className="size-4" />
                {t("sharing.share")}
              </Button>
            )}
            {editor && (
              <Button
                variant="secondary"
                onClick={() => {
                  setPanel("edit");
                }}
              >
                <Pencil aria-hidden className="size-4" />
                {t("common.edit")}
              </Button>
            )}
            {event.can_delete && (
              <Button
                variant="danger"
                busy={remove.isPending}
                onClick={() => {
                  if (globalThis.confirm(t("events.confirmDelete", { name: event.name })))
                    remove.mutate();
                }}
              >
                <Trash2 aria-hidden className="size-4" />
                {t("common.delete")}
              </Button>
            )}
          </div>
        }
      />
      <div className="space-y-6">
        <div className="space-y-2">
          <p className="text-sm text-neutral-600 dark:text-neutral-300">
            {eventFacts(event, t, i18n.language)}
          </p>
          {!confirmed && <Badge>{t(`events.statuses.${event.status}`)}</Badge>}
          {event.description && (
            <p className="max-w-3xl whitespace-pre-line text-sm text-neutral-600 dark:text-neutral-300">
              {event.description}
            </p>
          )}
        </div>
        {failure && <Alert>{errorMessage(failure, t)}</Alert>}
        <AssetFeed
          organization={organization}
          queryKey={["assets", organization.id, "event", event.id]}
          label={event.name}
          load={(cursor, signal) =>
            unwrap(
              api.GET("/api/v1/orgs/{org_id}/events/{event_id}/assets", {
                params: { path, query: { limit: PAGE_SIZE, cursor } },
                signal,
              }),
            )
          }
          empty={
            <EmptyState
              icon={<CalendarDays aria-hidden className="size-10 text-neutral-400" />}
              title={t("events.noAssetsTitle")}
            >
              {t("events.noAssets")}
            </EmptyState>
          }
          action={
            editor && confirmed
              ? (asset, focusable) => (
                  <button
                    type="button"
                    tabIndex={focusable ? 0 : -1}
                    className="mt-1 inline-flex items-center gap-1 rounded px-1 text-xs text-neutral-600 hover:bg-neutral-100 hover:text-red-700 focus-visible:outline-2 focus-visible:outline-indigo-600 dark:text-neutral-300 dark:hover:bg-neutral-800"
                    aria-label={t("events.removeAsset", { name: asset.name })}
                    onClick={() => {
                      removeAsset.mutate(asset.id);
                    }}
                  >
                    <X aria-hidden className="size-3" />
                    {t("common.remove")}
                  </button>
                )
              : undefined
          }
        />
      </div>
      {panel === "edit" && (
        <Dialog title={t("events.edit")} onClose={close}>
          <NameForm
            defaults={{ name: event.name, description: event.description }}
            submitLabel={t("common.save")}
            busy={update.isPending}
            error={update.error}
            onSubmit={(values) => {
              update.mutate(values);
            }}
          />
        </Dialog>
      )}
      {panel === "confirm" && (
        <ConfirmEvent organization={organization} event={event} onClose={close} />
      )}
      {panel === "share" && (
        <ShareDialog
          organization={organization}
          target={{ type: "event", id: event.id, name: event.name }}
          onClose={close}
        />
      )}
    </>
  );
}
