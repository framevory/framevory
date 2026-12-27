import type { QueryClient } from "@tanstack/react-query";

const LISTS = ["asset", "assets", "collections", "collection", "events", "event", "people", "home"];

/** Load everything again that shows which files are together. */
export async function refreshLibrary(queryClient: QueryClient, orgId: string): Promise<void> {
  await Promise.all(
    LISTS.map((list) => queryClient.invalidateQueries({ queryKey: [list, orgId] })),
  );
}
