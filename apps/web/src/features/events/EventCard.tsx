import { Link } from "@tanstack/react-router";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";

import type { Organization } from "../../lib/session";
import { AlbumCard, CARD_LINK } from "../library/Albums";
import { type Event, eventFacts } from "./events";

/** Card that opens an event; suggested events carry actions. */
export function EventCard({
  event,
  organization,
  actions,
}: {
  event: Event;
  organization: Organization;
  actions?: ReactNode;
}) {
  const { t, i18n } = useTranslation();
  return (
    <AlbumCard
      covers={event.cover_url ? [event.cover_url] : []}
      link={
        <Link
          to="/app/$orgSlug/events/$eventId"
          params={{ orgSlug: organization.slug, eventId: event.id }}
          className={CARD_LINK}
        >
          {event.name}
        </Link>
      }
      facts={eventFacts(event, t, i18n.language)}
      actions={actions}
    />
  );
}
