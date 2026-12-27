import type { SearchParams } from "./search";

const STORAGE_KEY = "framevory-result-order";

interface ResultOrder {
  search: string;
  ids: string[];
}

/** Return a text that is the same for the same search. */
function nameOf(orgId: string, { q, media, orientation, from, to }: SearchParams): string {
  return JSON.stringify([orgId, q, media, orientation, from, to]);
}

/** Keep the order of the shown results, so that a file page can go to the next one. */
export function rememberOrder(orgId: string, params: SearchParams, ids: string[]): void {
  const order: ResultOrder = { search: nameOf(orgId, params), ids };
  try {
    sessionStorage.setItem(STORAGE_KEY, JSON.stringify(order));
  } catch {
    // Without storage the file page shows no neighbors.
  }
}

/** Return the order of the results when this was the last search of the tab. */
export function recallOrder(orgId: string, params: SearchParams): string[] {
  try {
    const order = JSON.parse(sessionStorage.getItem(STORAGE_KEY) ?? "null") as ResultOrder | null;
    return order?.search === nameOf(orgId, params) ? order.ids : [];
  } catch {
    return [];
  }
}
