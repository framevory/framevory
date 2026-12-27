import type { operations } from "../../lib/api/schema";

type ListQuery = NonNullable<
  operations["asset_neighbors_api_v1_orgs__org_id__assets__asset_id__neighbors_get"]["parameters"]["query"]
>;

export const MEDIA = ["image", "video"] as const;
export const ORIENTATIONS = ["landscape", "portrait", "square"] as const;
export const SORTS = ["newest", "oldest", "date", "name"] as const;
const STATUSES = ["pending", "failed", "missing"] as const;
const LISTS = ["search", "favorites", "collection", "event", "person"] as const;

/** Filters that the library and the search share. */
export interface FilterParams {
  media?: (typeof MEDIA)[number];
  orientation?: (typeof ORIENTATIONS)[number];
  from?: string;
  to?: string;
}

/** Filters and order of the library as the address keeps them. */
export interface LibraryParams extends FilterParams {
  collection?: string;
  status?: (typeof STATUSES)[number];
  sort?: (typeof SORTS)[number];
}

/** Address of a file page: the list that it was opened from and the start time of a video. */
export interface FileParams extends LibraryParams {
  in?: (typeof LISTS)[number];
  album?: string;
  q?: string;
  t?: number;
}

const DAY = /^\d{4}-\d{2}-\d{2}$/;
const ID = /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i;

/** Return a value when it is one of the allowed strings. */
function pick<T extends string>(value: unknown, allowed: readonly T[]): T | undefined {
  return allowed.find((item) => item === value);
}

/** Return a value when it is a string with the right form. */
function match(value: unknown, form: RegExp): string | undefined {
  return typeof value === "string" && form.test(value) ? value : undefined;
}

/** Return search words that are not empty. */
export function words(value: unknown): string | undefined {
  return typeof value === "string" && value.trim() !== "" ? value : undefined;
}

/** Keep only valid filters of an address. */
export function filterParams(search: Record<string, unknown>): FilterParams {
  return {
    media: pick(search.media, MEDIA),
    orientation: pick(search.orientation, ORIENTATIONS),
    from: match(search.from, DAY),
    to: match(search.to, DAY),
  };
}

/** Keep only valid parameters of the library address. */
export function libraryParams(search: Record<string, unknown>): LibraryParams {
  return {
    ...filterParams(search),
    collection: match(search.collection, ID),
    status: pick(search.status, STATUSES),
    sort: pick(search.sort, SORTS),
  };
}

/** Keep only valid parameters of the address of a file page. */
export function fileParams(search: Record<string, unknown>): FileParams {
  const start =
    typeof search.t === "number" || typeof search.t === "string" ? Number(search.t) : NaN;
  return {
    ...libraryParams(search),
    in: pick(search.in, LISTS),
    album: match(search.album, ID),
    q: words(search.q),
    t: Number.isFinite(start) && start >= 0 ? Math.floor(start) : undefined,
  };
}

/** Return the start time of a moment of a video for the address. */
export function moment(startMs: number): FileParams {
  return { t: Math.floor(startMs / 1000) };
}

/** Return true when a library address narrows the list. */
export function isFiltered(params: LibraryParams): boolean {
  return Object.entries(params).some(([key, value]) => key !== "sort" && value !== undefined);
}

/** Return the query that selects the files of a library address. */
export function libraryQuery(params: LibraryParams): ListQuery {
  return {
    media: params.media,
    orientation: params.orientation,
    captured_from: params.from,
    captured_to: params.to,
    collection_id: params.collection,
    status: params.status,
    sort: params.sort,
  };
}

/** Return the query that selects the list of a file page; search results have none. */
export function listQuery(params: FileParams): ListQuery | undefined {
  switch (params.in) {
    case undefined:
      return libraryQuery(params);
    case "search":
      return undefined;
    case "favorites":
      return { favorites: true };
    case "collection":
      return { collection_id: params.album };
    case "event":
      return { event_id: params.album };
    case "person":
      return { person_id: params.album };
  }
}
