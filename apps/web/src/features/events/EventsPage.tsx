import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useParams, useSearch } from "@tanstack/react-router";
import { CalendarDays, Check, Plus, WandSparkles, X } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { Dialog } from "../../components/Dialog";
import { Alert, Button, EmptyState, PageHeader, Spinner } from "../../components/ui";
import { api, unwrap } from "../../lib/api/client";
import { errorMessage } from "../../lib/errors";
import type { Organization } from "../../lib/session";
import { AlbumGrid } from "../library/Albums";
import { NameForm, type NameValues } from "../library/NameForm";
import { OrgPage } from "../library/OrgPage";
import { EventCard } from "./EventCard";
import type { Event } from "./events";
import { ConfirmEvent } from "./ConfirmEvent";

export interface EventsSearch {
  status?: "suggested";
}

/** Keep only the known list choice of the events page. */
export function eventsSearch(search: Record<string, unknown>): EventsSearch {
  return search.status === "suggested" ? { status: "suggested" } : {};
}

/** Confirmed events, and suggestions for editors to review. */
export function EventsPage() {
  const { orgSlug } = useParams({ from: "/app/$orgSlug/events" });
  return (
    <OrgPage orgSlug={orgSlug}>{(organization) => <Events organization={organization} />}</OrgPage>
  );
}

const TAB =
  "rounded-md px-3 py-1.5 text-sm font-medium focus-visible:outline-2 focus-visible:outline-indigo-600";
const TAB_ACTIVE =
  "bg-white shadow-sm ring-1 ring-neutral-200 dark:bg-neutral-800 dark:ring-neutral-700";

/** Tabs, actions and the list of events. */
function Events({ organization }: { organization: Organization }) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const { status } = useSearch({ from: "/app/$orgSlug/events" });
  const editor = organization.role !== "viewer";
  const showing = editor && status === "suggested" ? "suggested" : "confirmed";
  const [creating, setCreating] = useState(false);
  const [confirming, setConfirming] = useState<Event>();
  const events = useQuery({
    queryKey: ["events", organization.id, showing],
    queryFn: ({ signal }) =>
      unwrap(
        api.GET("/api/v1/orgs/{org_id}/events", {
          params: { path: { org_id: organization.id }, query: { status: showing } },
          signal,
        }),
      ),
  });
  const refresh = () => queryClient.invalidateQueries({ queryKey: ["events", organization.id] });
  const suggest = useMutation({
    mutationFn: () =>
      unwrap(
        api.POST("/api/v1/orgs/{org_id}/events/suggest", {
          params: { path: { org_id: organization.id } },
        }),
      ),
  });
  const dismiss = useMutation({
    mutationFn: (eventId: string) =>
      unwrap(
        api.POST("/api/v1/orgs/{org_id}/events/{event_id}/dismiss", {
          params: { path: { org_id: organization.id, event_id: eventId } },
        }),
      ),
    onSettled: async () => {
      await refresh();
      await queryClient.invalidateQueries({ queryKey: ["home", organization.id] });
    },
  });

  return (
    <>
      <PageHeader
        title={t("nav.events")}
        actions={
          editor && (
            <div className="flex flex-wrap gap-2">
              <Button
                variant="secondary"
                busy={suggest.isPending}
                onClick={() => {
                  suggest.mutate();
                }}
              >
                <WandSparkles aria-hidden className="size-4" />
                {t("events.findSuggestions")}
              </Button>
              <Button
                onClick={() => {
                  setCreating(true);
                }}
              >
                <Plus aria-hidden className="size-4" />
                {t("events.create")}
              </Button>
            </div>
          )
        }
      />
      <div className="space-y-4">
        {editor && (
          <nav
            aria-label={t("events.lists")}
            className="inline-flex gap-1 rounded-lg bg-neutral-100 p-1 dark:bg-neutral-900"
          >
            <Link
              to="/app/$orgSlug/events"
              params={{ orgSlug: organization.slug }}
              search={{}}
              className={`${TAB} ${showing === "confirmed" ? TAB_ACTIVE : ""}`}
              aria-current={showing === "confirmed" ? "page" : undefined}
            >
              {t("events.confirmedTab")}
            </Link>
            <Link
              to="/app/$orgSlug/events"
              params={{ orgSlug: organization.slug }}
              search={{ status: "suggested" }}
              className={`${TAB} ${showing === "suggested" ? TAB_ACTIVE : ""}`}
              aria-current={showing === "suggested" ? "page" : undefined}
            >
              {t("events.suggestedTab")}
            </Link>
          </nav>
        )}
        {suggest.isSuccess && <Alert tone="info">{t("events.suggestQueued")}</Alert>}
        {(suggest.error ?? dismiss.error) && (
          <Alert>{errorMessage(suggest.error ?? dismiss.error, t)}</Alert>
        )}
        {events.isPending && <Spinner label={t("common.loading")} />}
        {events.isError && <Alert>{errorMessage(events.error, t)}</Alert>}
        {events.data?.length === 0 && (
          <EmptyState
            icon={<CalendarDays aria-hidden className="size-10 text-neutral-400" />}
            title={
              showing === "suggested" ? t("events.noSuggestionsTitle") : t("events.emptyTitle")
            }
          >
            {showing === "suggested"
              ? t("events.noSuggestions")
              : editor
                ? t("events.emptyEditor")
                : t("events.emptyViewer")}
          </EmptyState>
        )}
        {events.data && events.data.length > 0 && (
          <AlbumGrid label={t("nav.events")}>
            {events.data.map((event) => (
              <EventCard
                key={event.id}
                event={event}
                organization={organization}
                actions={
                  event.status === "suggested" && (
                    <>
                      <Button
                        variant="secondary"
                        aria-label={t("events.confirmName", { name: event.name })}
                        onClick={() => {
                          setConfirming(event);
                        }}
                      >
                        <Check aria-hidden className="size-4" />
                        {t("events.confirm")}
                      </Button>
                      <Button
                        variant="ghost"
                        busy={dismiss.isPending && dismiss.variables === event.id}
                        aria-label={t("events.dismissName", { name: event.name })}
                        onClick={() => {
                          dismiss.mutate(event.id);
                        }}
                      >
                        <X aria-hidden className="size-4" />
                        {t("events.dismiss")}
                      </Button>
                    </>
                  )
                }
              />
            ))}
          </AlbumGrid>
        )}
      </div>
      {creating && (
        <CreateEvent
          organization={organization}
          onClose={() => {
            setCreating(false);
          }}
        />
      )}
      {confirming && (
        <ConfirmEvent
          organization={organization}
          event={confirming}
          onClose={() => {
            setConfirming(undefined);
          }}
        />
      )}
    </>
  );
}

/** Dialog that creates a confirmed event by hand and opens it. */
function CreateEvent({
  organization,
  onClose,
}: {
  organization: Organization;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const create = useMutation({
    mutationFn: (body: NameValues) =>
      unwrap(
        api.POST("/api/v1/orgs/{org_id}/events", {
          params: { path: { org_id: organization.id } },
          body,
        }),
      ),
    onSuccess: async (event) => {
      await queryClient.invalidateQueries({ queryKey: ["events", organization.id] });
      await navigate({
        to: "/app/$orgSlug/events/$eventId",
        params: { orgSlug: organization.slug, eventId: event.id },
      });
    },
  });
  return (
    <Dialog title={t("events.create")} onClose={onClose}>
      <NameForm
        submitLabel={t("events.createSubmit")}
        busy={create.isPending}
        error={create.error}
        onSubmit={(values) => {
          create.mutate(values);
        }}
      />
    </Dialog>
  );
}
