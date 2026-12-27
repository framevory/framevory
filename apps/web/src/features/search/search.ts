import type { Schemas } from "../../lib/api/client";
import { type FilterParams, filterParams, words } from "../library/listing";

export type SearchOut = Schemas["SearchOut"];
export type SearchHit = Schemas["SearchHitOut"];
export type SearchMatches = Schemas["SearchMatchesOut"];
export type AppliedFilters = Schemas["SearchFiltersBody"];
export type FilterName = SearchOut["parsed"][number];

/** Search text and explicit filters as the address keeps them. */
export interface SearchParams extends FilterParams {
  q?: string;
}

const CITATION = /\[asset:([0-9a-fA-F-]{36})\]/g;

/** Keep only valid search parameters of the address. */
export function searchParams(search: Record<string, unknown>): SearchParams {
  return { q: words(search.q), ...filterParams(search) };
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
