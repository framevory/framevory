import type { TFunction } from "i18next";

import type { Schemas } from "../../lib/api/client";
import { formatCaptureRange } from "../../lib/format";

export type Event = Schemas["EventOut"];
export type EventStatus = Schemas["EventStatus"];

/** Return the days and size of an event, for example 3–5 May 2024 · 12 items. */
export function eventFacts(event: Event, t: TFunction, locale: string): string {
  const count = t("collections.count", { count: event.asset_count });
  if (!event.starts_at || !event.ends_at) return count;
  return `${formatCaptureRange(event.starts_at, event.ends_at, locale)} · ${count}`;
}
