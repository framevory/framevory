import { useInfiniteQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";

import { State } from "../../components/State";
import { Table } from "../../components/Table";
import { Alert, Button, Card, Spinner } from "../../components/ui";
import type { Schemas } from "../../lib/api/client";
import { errorMessage } from "../../lib/errors";

type Page = Schemas["AuditPage"];

type Event = Page["items"][number];

/** Identifier in small letters below a text. */
function Id({ value }: { value: string }) {
  return <span className="block font-mono text-xs text-muted">{value}</span>;
}

/** Name of the person; somebody who is not a member now shows as an identifier. */
function Actor({ event }: { event: Event }) {
  const { t } = useTranslation();
  if (event.actor_name) return event.actor_name;
  if (!event.actor_user_id) return "—";
  return (
    <>
      {t("audit.notMember")}
      <Id value={event.actor_user_id} />
    </>
  );
}

/** Paged audit events, newest first. */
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
            caption={t("activity.audit")}
            columns={[
              { key: "time", label: t("audit.time") },
              { key: "action", label: t("audit.action") },
              { key: "actor", label: t("audit.actor") },
              { key: "result", label: t("audit.result") },
            ]}
          >
            {items.map((event) => (
              <tr key={event.id}>
                <td className="whitespace-nowrap">{format.format(new Date(event.created_at))}</td>
                <td className="whitespace-nowrap text-ink" title={event.action}>
                  {t(`audit.actions.${event.action}`, { defaultValue: event.action })}
                  {event.target_id && <Id value={event.target_id} />}
                </td>
                <td className="min-w-40">
                  <Actor event={event} />
                </td>
                <td>
                  <State tone={event.result === "success" ? "ok" : "warning"}>
                    {t(`audit.results.${event.result}`, { defaultValue: event.result })}
                  </State>
                </td>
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
