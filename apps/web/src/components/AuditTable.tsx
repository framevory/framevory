import { useInfiniteQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";

import type { Schemas } from "../lib/api/client";
import { errorMessage } from "../lib/errors";
import { Alert, Button, Spinner } from "./ui";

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
      <div className="overflow-x-auto">
        <table className="min-w-full text-left text-sm">
          <thead className="text-xs uppercase text-neutral-500">
            <tr>
              <th scope="col" className="py-2 pr-4">
                {t("audit.time")}
              </th>
              <th scope="col" className="py-2 pr-4">
                {t("audit.action")}
              </th>
              <th scope="col" className="py-2 pr-4">
                {t("audit.result")}
              </th>
              <th scope="col" className="py-2 pr-4">
                {t("audit.target")}
              </th>
              <th scope="col" className="py-2">
                {t("audit.actor")}
              </th>
            </tr>
          </thead>
          <tbody className="divide-y divide-neutral-200 dark:divide-neutral-800">
            {items.map((event) => (
              <tr key={event.id}>
                <td className="whitespace-nowrap py-2 pr-4">
                  {format.format(new Date(event.created_at))}
                </td>
                <td className="py-2 pr-4 font-mono text-xs">{event.action}</td>
                <td className="py-2 pr-4">
                  {t(`audit.results.${event.result}`, { defaultValue: event.result })}
                </td>
                <td className="py-2 pr-4 font-mono text-xs">
                  {event.target_type ? `${event.target_type}:${event.target_id ?? ""}` : "—"}
                </td>
                <td className="py-2 font-mono text-xs">{event.actor_user_id ?? "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {items.length === 0 && <p className="text-sm text-neutral-500">{t("audit.empty")}</p>}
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
