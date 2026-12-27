import { useInfiniteQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";

import type { Schemas } from "../lib/api/client";
import { errorMessage } from "../lib/errors";
import { State } from "./State";
import { Table } from "./Table";
import { Alert, Button, Card, Spinner } from "./ui";

type Page = Schemas["AuditPage"];

/** Paged audit events, newest first; actors show as ids because events hold no personal data. */
export function AuditTable({
  queryKey,
  load,
}: {
  queryKey: readonly unknown[];
  load: (cursor?: string) => Promise<Page>;
}) {
  const { t, i18n } = useTranslation();
  const events = useInfiniteQuery({
    queryKey,
    queryFn: ({ pageParam }) => load(pageParam),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (page) => page.next_cursor ?? undefined,
  });
  if (events.isPending) return <Spinner label={t("common.loading")} />;
  if (events.isError) return <Alert>{errorMessage(events.error, t)}</Alert>;
  const items = events.data.pages.flatMap((page) => page.items);
  const format = new Intl.DateTimeFormat(i18n.language, {
    dateStyle: "medium",
    timeStyle: "medium",
  });
  return (
    <div className="space-y-4">
      {items.length > 0 && (
        <Card flush>
          <Table
            caption={t("audit.events")}
            columns={[
              { key: "time", label: t("audit.time") },
              { key: "action", label: t("audit.action") },
              { key: "result", label: t("audit.result") },
              { key: "target", label: t("audit.target") },
              { key: "actor", label: t("audit.actor") },
            ]}
          >
            {items.map((event) => (
              <tr key={event.id}>
                <td className="whitespace-nowrap">{format.format(new Date(event.created_at))}</td>
                <td className="font-mono text-xs text-ink">{event.action}</td>
                <td>
                  <State tone={event.result === "success" ? "ok" : "warning"}>
                    {t(`audit.results.${event.result}`, { defaultValue: event.result })}
                  </State>
                </td>
                <td className="font-mono text-xs">
                  {event.target_type ? `${event.target_type}:${event.target_id ?? ""}` : "—"}
                </td>
                <td className="font-mono text-xs">{event.actor_user_id ?? "—"}</td>
              </tr>
            ))}
          </Table>
        </Card>
      )}
      {items.length === 0 && <p className="text-sm text-muted">{t("audit.empty")}</p>}
      {events.hasNextPage && (
        <Button
          variant="secondary"
          busy={events.isFetchingNextPage}
          onClick={() => void events.fetchNextPage()}
        >
          {t("common.loadMore")}
        </Button>
      )}
    </div>
  );
}
