import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useParams } from "@tanstack/react-router";
import { CalendarDays, Check, Link2, Pencil, Trash2, X } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { BACK_LINK, BackLabel } from "../../components/BackLink";
import { Dialog } from "../../components/Dialog";
import { Menu, type MenuItem } from "../../components/Menu";
import { State } from "../../components/State";
import { Alert, Button, EmptyState, PageHeader, Spinner } from "../../components/ui";
import { api, unwrap } from "../../lib/api/client";
import { errorMessage } from "../../lib/errors";
import { usePolicies } from "../../lib/policies";
import type { Organization } from "../../lib/session";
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
        className={BACK_LINK}
      >
        <BackLabel>{t("events.back")}</BackLabel>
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
  const actions: MenuItem[] = [];
  if (editor) {
    actions.push({
      key: "edit",
      label: t("common.edit"),
      icon: <Pencil aria-hidden className="size-4" />,
      onSelect: () => {
        setPanel("edit");
      },
    });
  }
  if (event.can_delete) {
    actions.push({
      key: "delete",
      label: t("common.delete"),
      icon: <Trash2 aria-hidden className="size-4" />,
      danger: true,
      onSelect: () => {
        if (globalThis.confirm(t("events.confirmDelete", { name: event.name }))) remove.mutate();
      },
    });
  }
  const failure = dismiss.error ?? remove.error ?? removeAsset.error;

  return (
    <>
      <PageHeader
        title={event.name}
        intro={eventFacts(event, t, i18n.language)}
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
                <Link2 aria-hidden className="size-4" />
                {t("sharing.share")}
              </Button>
            )}
            {actions.length > 0 && <Menu label={t("common.more")} items={actions} />}
          </div>
        }
      />
      <div className="space-y-6">
        {!confirmed && (
          <State tone={event.status === "suggested" ? "warning" : "off"}>
            {t(`events.statuses.${event.status}`)}
          </State>
        )}
        {event.description && (
          <p className="max-w-2xl whitespace-pre-line text-sm">{event.description}</p>
        )}
        {failure && <Alert>{errorMessage(failure, t)}</Alert>}
        <AssetFeed
          organization={organization}
          queryKey={["assets", organization.id, "event", event.id]}
          listing={{ in: "event", album: event.id }}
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
              icon={<CalendarDays aria-hidden className="size-6" />}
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
                    className="mt-1 -ml-1 inline-flex items-center gap-1 rounded-md px-1 text-xs text-muted hover:bg-hover hover:text-ink"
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
