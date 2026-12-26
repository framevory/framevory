import type { Schemas } from "../../lib/api/client";

export type SearchOut = Schemas["SearchOut"];
export type SearchHit = Schemas["SearchHitOut"];
export type SearchMatches = Schemas["SearchMatchesOut"];
export type AppliedFilters = Schemas["SearchFiltersBody"];
export type FilterName = SearchOut["parsed"][number];

export const MEDIA = ["image", "video"] as const;
export const ORIENTATIONS = ["landscape", "portrait", "square"] as const;
export type Media = (typeof MEDIA)[number];
export type Orientation = (typeof ORIENTATIONS)[number];

/** Search text and explicit filters as the address keeps them. */
export interface SearchParams {
  q?: string;
  media?: Media;
  orientation?: Orientation;
  from?: string;
  to?: string;
}

const DAY = /^\d{4}-\d{2}-\d{2}$/;
const CITATION = /\[asset:([0-9a-fA-F-]{36})\]/g;

/** Return a value when it is one of the allowed strings. */
function pick<T extends string>(value: unknown, allowed: readonly T[]): T | undefined {
  return allowed.find((item) => item === value);
}

/** Keep only valid search parameters of the address. */
export function searchParams(search: Record<string, unknown>): SearchParams {
  const day = (value: unknown) =>
    typeof value === "string" && DAY.test(value) ? value : undefined;
  return {
    q: typeof search.q === "string" && search.q.trim() !== "" ? search.q : undefined,
    media: pick(search.media, MEDIA),
    orientation: pick(search.orientation, ORIENTATIONS),
    from: day(search.from),
    to: day(search.to),
  };
}

/** Return true when the address asks for a search. */
export function isActive(params: SearchParams): boolean {
  return Object.values(params).some((value) => value !== undefined);
}

/** Return the body fields that both search requests share. */
export function searchBody(params: SearchParams) {
  return {
    query: params.q ?? "",
    filters: {
      media: params.media,
      orientation: params.orientation,
      captured_from: params.from,
      captured_to: params.to,
      favorites: false,
    },
    parse_query: true,
  };
}

/** Repeat a search with what it applied, but without one filter. */
export function withoutFilter(
  query: string,
  applied: AppliedFilters,
  removed: FilterName,
): SearchParams {
  const dates = removed !== "captured";
  return {
    q: query || undefined,
    media: removed === "media" ? undefined : (applied.media ?? undefined),
    orientation: removed === "orientation" ? undefined : (applied.orientation ?? undefined),
    from: dates ? (applied.captured_from ?? undefined) : undefined,
    to: dates ? (applied.captured_to ?? undefined) : undefined,
  };
}

export type AnswerPart = { text: string } | { assetId: string };

/** Split an assistant answer into text and asset citations. */
export function answerParts(answer: string): AnswerPart[] {
  const parts: AnswerPart[] = [];
  let last = 0;
  for (const match of answer.matchAll(CITATION)) {
    if (match.index > last) parts.push({ text: answer.slice(last, match.index) });
    parts.push({ assetId: (match[1] ?? "").toLowerCase() });
    last = match.index + match[0].length;
  }
  if (last < answer.length) parts.push({ text: answer.slice(last) });
  return parts;
}
