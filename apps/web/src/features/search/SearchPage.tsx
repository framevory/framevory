import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { Link, useNavigate, useParams, useSearch } from "@tanstack/react-router";
import { ChevronDown, LoaderCircle, Search, SearchX, X } from "lucide-react";
import { type ReactNode, useState } from "react";
import { useTranslation } from "react-i18next";

import { Alert, Button, EmptyState, Spinner } from "../../components/ui";
import { api, unwrap } from "../../lib/api/client";
import { errorMessage } from "../../lib/errors";
import { formatDay, formatDuration } from "../../lib/format";
import { useCanDownload } from "../../lib/policies";
import { type Organization, useOrganization, useSession } from "../../lib/session";
import { momentSearch } from "../library/assets";
import { AssetGrid } from "../library/AssetGrid";
import { AssetTile } from "../library/AssetTile";
import { AssistantPanel } from "./AssistantPanel";
import {
  type FilterName,
  isActive,
  MEDIA,
  ORIENTATIONS,
  searchBody,
  type SearchHit,
  type SearchMatches,
  type SearchOut,
  type SearchParams,
  withoutFilter,
} from "./search";

const PAGE_SIZE = 48;
const MATCHES_FRESH_MS = 60_000;
const ROUTE = "/app/$orgSlug/search";

type Translate = ReturnType<typeof useTranslation>["t"];

/** Search the library with words and filters, with the assistant beside the results. */
export function SearchPage() {
  const { t } = useTranslation();
  const { orgSlug } = useParams({ from: ROUTE });
  const params = useSearch({ from: ROUTE });
  const { organization, isPending } = useOrganization(orgSlug);
  if (isPending) return <Spinner label={t("common.loading")} />;
  if (!organization) return <Alert>{t("errors.not_found")}</Alert>;
  return <SearchView organization={organization} params={params} />;
}

/** The filters, the results and the assistant. */
function SearchView({
  organization,
  params,
}: {
  organization: Organization;
  params: SearchParams;
}) {
  const { t } = useTranslation();
  const navigate = useNavigate({ from: ROUTE });
  const features = useQuery({
    queryKey: ["search-features", organization.id],
    queryFn: ({ signal }) =>
      unwrap(
        api.GET("/api/v1/orgs/{org_id}/search/features", {
          params: { path: { org_id: organization.id } },
          signal,
        }),
      ),
  });
  const show = (next: SearchParams) => void navigate({ search: next });
  return (
    <div className="flex flex-1 max-xl:flex-col">
      <div className="min-w-0 flex-1 px-4 py-6 md:px-8 md:py-7">
        <h1 className="mb-4 text-title text-ink">{t("search.title")}</h1>
        <div className="space-y-6">
          <FilterBar params={params} onChange={show} />
          <Results
            key={JSON.stringify(params)}
            organization={organization}
            params={params}
            matching={features.data?.matching ?? false}
            semantic={features.data?.semantic ?? false}
            onChange={show}
          />
        </div>
      </div>
      {features.data?.assistant && <AssistantPanel organization={organization} />}
    </div>
  );
}

const CHIP =
  "inline-flex h-8.5 items-center gap-1.5 rounded-lg border text-sm font-medium focus-within:outline-2 focus-within:outline-offset-2 focus-within:outline-focus";

/** Return the classes of a filter; a filter in use stands out. */
function chipClass(used: boolean): string {
  return `${CHIP} ${used ? "border-line-strong bg-hover text-ink" : "border-line text-body hover:bg-soft"}`;
}

/** Filter with a list of choices; its first choice shows the name of the filter. */
function ChoiceChip<T extends string>({
  label,
  value,
  choices,
  onChange,
}: {
  label: string;
  value: T | undefined;
  choices: readonly { value: T; label: string }[];
  onChange: (value: T | undefined) => void;
}) {
  return (
    <span className={`relative ${chipClass(value !== undefined)}`}>
      <select
        aria-label={label}
        value={value ?? ""}
        className="h-full appearance-none rounded-lg bg-transparent pl-3 pr-8 outline-none"
        onChange={(event) => {
          onChange(choices.find((choice) => choice.value === event.target.value)?.value);
        }}
      >
        <option value="" className="bg-raised">
          {label}
        </option>
        {choices.map((choice) => (
          <option key={choice.value} value={choice.value} className="bg-raised">
            {choice.label}
          </option>
        ))}
      </select>
      <ChevronDown aria-hidden className="pointer-events-none absolute right-2.5 size-3.5" />
    </span>
  );
}

/** Filter with one day. */
function DayChip({
  label,
  value,
  min,
  max,
  onChange,
}: {
  label: string;
  value: string | undefined;
  min?: string;
  max?: string;
  onChange: (value: string | undefined) => void;
}) {
  return (
    <label className={`${chipClass(value !== undefined)} pl-3 pr-2`}>
      {label}
      <input
        type="date"
        value={value ?? ""}
        min={min}
        max={max}
        className={`bg-transparent font-normal outline-none ${value ? "" : "text-muted"}`}
        onChange={(event) => {
          onChange(event.target.value || undefined);
        }}
      />
    </label>
  );
}

/** Explicit filters; they replace filters that the search finds in the words. */
function FilterBar({
  params,
  onChange,
}: {
  params: SearchParams;
  onChange: (next: SearchParams) => void;
}) {
  const { t } = useTranslation();
  return (
    <fieldset className="flex flex-wrap gap-2">
      <legend className="sr-only">{t("search.filters")}</legend>
      <ChoiceChip
        label={t("search.mediaLabel")}
        value={params.media}
        choices={MEDIA.map((value) => ({ value, label: t(`search.media.${value}`) }))}
        onChange={(media) => {
          onChange({ ...params, media });
        }}
      />
      <ChoiceChip
        label={t("search.orientationLabel")}
        value={params.orientation}
        choices={ORIENTATIONS.map((value) => ({ value, label: t(`search.orientation.${value}`) }))}
        onChange={(orientation) => {
          onChange({ ...params, orientation });
        }}
      />
      <DayChip
        label={t("search.from")}
        value={params.from}
        max={params.to}
        onChange={(from) => {
          onChange({ ...params, from });
        }}
      />
      <DayChip
        label={t("search.to")}
        value={params.to}
        min={params.from}
        onChange={(to) => {
          onChange({ ...params, to });
        }}
      />
    </fieldset>
  );
}

/** Results of the search in the address; percentages follow when the AI model compared them. */
function Results({
  organization,
  params,
  matching,
  semantic,
  onChange,
}: {
  organization: Organization;
  params: SearchParams;
  matching: boolean;
  semantic: boolean;
  onChange: (next: SearchParams) => void;
}) {
  const { t } = useTranslation();
  const active = isActive(params);
  const results = useInfiniteQuery({
    queryKey: ["search", organization.id, params],
    enabled: active,
    initialPageParam: undefined as string | undefined,
    queryFn: ({ pageParam, signal }) =>
      unwrap(
        api.POST("/api/v1/orgs/{org_id}/search", {
          params: { path: { org_id: organization.id } },
          body: { ...searchBody(params), limit: PAGE_SIZE, cursor: pageParam },
          signal,
        }),
      ),
    getNextPageParam: (page) => page.next_cursor ?? undefined,
  });
  const first = results.data?.pages[0];
  const comparable = matching && first !== undefined && first.mode !== "filters";
  const matches = useQuery({
    queryKey: ["search-matches", organization.id, params],
    enabled: comparable,
    retry: false,
    staleTime: MATCHES_FRESH_MS,
    refetchOnWindowFocus: false,
    queryFn: ({ signal }) =>
      unwrap(
        api.POST("/api/v1/orgs/{org_id}/search/matches", {
          params: { path: { org_id: organization.id } },
          body: searchBody(params),
          signal,
        }),
      ),
  });
  if (!active) {
    return (
      <EmptyState icon={<Search aria-hidden className="size-6" />} title={t("search.startTitle")}>
        {t("search.hint")}
      </EmptyState>
    );
  }
  if (results.isPending) return <Spinner label={t("search.searching")} />;
  if (results.isError) return <Alert>{errorMessage(results.error, t)}</Alert>;
  if (!first) return null;
  const comparing = comparable && matches.isPending;
  const compared = new Set(matches.data?.compared);
  const hits = results.data.pages
    .flatMap((page) => page.hits)
    .filter((hit) => !compared.has(hit.asset_id));
  const more = results.hasNextPage && (
    <div className="flex justify-center">
      <Button
        variant="secondary"
        busy={results.isFetchingNextPage}
        onClick={() => void results.fetchNextPage()}
      >
        {t("library.loadMore")}
      </Button>
    </div>
  );
  return (
    <section aria-label={t("search.results")} className="space-y-6">
      <ParsedFilters
        result={first}
        onRemove={(name) => {
          onChange(withoutFilter(first.query, first.filters, name));
        }}
      />
      {first.mode === "keyword" && !comparable && (
        <Alert tone="info">{t("search.keywordMode")}</Alert>
      )}
      {comparing && (
        <p role="status" className="flex items-center gap-2 text-sm text-muted">
          <LoaderCircle aria-hidden className="size-4 motion-safe:animate-spin" />
          {t("search.comparing")}
        </p>
      )}
      {matches.isError && (
        <Alert tone="info">
          {t("search.notCompared", { reason: errorMessage(matches.error, t) })}
        </Alert>
      )}
      {matches.data ? (
        <>
          {!matches.data.complete && !semantic && <LimitedWarning />}
          <Matches result={first} matches={matches.data} organization={organization} />
          {(hits.length > 0 || results.hasNextPage) && (
            <OtherResults>
              <HitGrid hits={hits} organization={organization} label={t("search.others")} />
              {more}
            </OtherResults>
          )}
        </>
      ) : (
        <>
          {hits.length > 0 && (
            <HitGrid hits={hits} organization={organization} label={t("search.results")} />
          )}
          {hits.length === 0 && !comparing && <NoResults result={first} />}
          {more}
        </>
      )}
    </section>
  );
}

/** Warn that the AI model alone did not compare every file, and say who can change this. */
function LimitedWarning() {
  const { t } = useTranslation();
  const admin = useSession().data?.is_instance_admin;
  return (
    <Alert tone="warning">
      {t("search.limited")}{" "}
      {admin ? (
        <Link to="/admin/providers" className="font-medium underline">
          {t("search.limitedChange")}
        </Link>
      ) : (
        t("search.limitedAsk")
      )}
    </Alert>
  );
}

const MATCH_GROUPS = [
  { name: "strong", from: 80, tone: "bg-match-strong text-match-strong-ink" },
  { name: "possible", from: 50, tone: "bg-match-possible text-match-possible-ink" },
  { name: "weak", from: 0, tone: "bg-match-weak text-match-weak-ink" },
] as const; // percent

/** Return the group of a percentage. */
function matchGroup(percent: number) {
  return MATCH_GROUPS.find((group) => percent >= group.from) ?? MATCH_GROUPS[2];
}

/** Assets that fit the search, in groups from strong to weak, with the reason of the AI model. */
function Matches({
  result,
  matches,
  organization,
}: {
  result: SearchOut;
  matches: SearchMatches;
  organization: Organization;
}) {
  const { t } = useTranslation();
  const count = matches.compared.length;
  return (
    <>
      {matches.matches.length === 0 && <NoResults result={result} />}
      {MATCH_GROUPS.map((group) => {
        const items = matches.matches.filter((match) => matchGroup(match.percent) === group);
        if (items.length === 0) return null;
        const title = t(`search.groups.${group.name}`);
        return (
          <section key={group.name} className="space-y-3">
            <h2 className="flex items-baseline gap-2.5 text-section text-ink">
              <span
                aria-hidden
                className={`size-2.5 rounded-[3px] outline outline-current/60 ${group.tone}`}
              />
              {title}
              <span className="text-sm font-normal text-muted">
                {t("collections.count", { count: items.length })}
              </span>
            </h2>
            <AssetGrid
              items={items.map((match) => ({ ...match, id: match.hit.asset_id }))}
              label={title}
              renderItem={(match, focusable) => (
                <HitTile
                  hit={match.hit}
                  percent={match.percent}
                  reason={match.reason}
                  organization={organization}
                  focusable={focusable}
                />
              )}
            />
          </section>
        );
      })}
      <p className="border-t border-line pt-4 text-xs text-muted">
        {matches.complete
          ? t("search.comparedAll", { count })
          : t("search.comparedNear", { count })}{" "}
        {t("search.matchingPrivacy")}
      </p>
    </>
  );
}

/** Results that the AI model did not compare; they show on request. */
function OtherResults({ children }: { children: ReactNode }) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  if (open) {
    return (
      <div className="space-y-4">
        <h2 className="text-section text-ink">{t("search.others")}</h2>
        {children}
      </div>
    );
  }
  return (
    <div>
      <Button
        variant="secondary"
        onClick={() => {
          setOpen(true);
        }}
      >
        {t("search.showOthers")}
      </Button>
    </div>
  );
}

/** Grid of results without a percentage. */
function HitGrid({
  hits,
  organization,
  label,
}: {
  hits: SearchHit[];
  organization: Organization;
  label: string;
}) {
  return (
    <AssetGrid
      items={hits.map((hit) => ({ ...hit, id: hit.asset_id }))}
      label={label}
      renderItem={(hit, focusable) => (
        <HitTile hit={hit} organization={organization} focusable={focusable} />
      )}
    />
  );
}

/** Return a label for each filter that a search applied. */
function filterLabels(result: SearchOut, t: Translate, locale: string): [FilterName, string][] {
  const { media, orientation, captured_from: from, captured_to: to } = result.filters;
  const labels: [FilterName, string][] = [];
  if (media) labels.push(["media", t(`search.media.${media}`)]);
  if (orientation) labels.push(["orientation", t(`search.orientation.${orientation}`)]);
  if (from && to) {
    const range = { from: formatDay(from, locale), to: formatDay(to, locale) };
    labels.push(["captured", t("search.captured.range", range)]);
  } else if (from) {
    labels.push(["captured", t("search.captured.since", { from: formatDay(from, locale) })]);
  } else if (to) {
    labels.push(["captured", t("search.captured.until", { to: formatDay(to, locale) })]);
  }
  return labels;
}

/** Filters that the search found in the words; removing one repeats the search without it. */
function ParsedFilters({
  result,
  onRemove,
}: {
  result: SearchOut;
  onRemove: (name: FilterName) => void;
}) {
  const { t, i18n } = useTranslation();
  const labels = filterLabels(result, t, i18n.language).filter(([name]) =>
    result.parsed.includes(name),
  );
  if (labels.length === 0) return null;
  return (
    <ul aria-label={t("search.appliedFilters")} className="flex flex-wrap gap-2">
      {labels.map(([name, label]) => (
        <li key={name} className={`${chipClass(true)} pl-3 pr-1.5`}>
          <span>{label}</span>
          <span className="font-normal text-muted">{t("search.fromYourWords")}</span>
          <button
            type="button"
            className="rounded-md p-1 text-muted hover:text-ink"
            aria-label={t("search.removeFilter", { filter: label })}
            onClick={() => {
              onRemove(name);
            }}
          >
            <X aria-hidden className="size-3.5" />
          </button>
        </li>
      ))}
    </ul>
  );
}

/** Empty state that names what the search applied. */
function NoResults({ result }: { result: SearchOut }) {
  const { t, i18n } = useTranslation();
  const labels = filterLabels(result, t, i18n.language).map(([, label]) => label);
  return (
    <EmptyState icon={<SearchX aria-hidden className="size-6" />} title={t("search.noResults")}>
      {labels.length > 0
        ? t("search.noResultsFilters", { filters: labels.join(", ") })
        : t("search.noResultsWords")}
    </EmptyState>
  );
}

/** Links to the moments of a video that matched, such as "1:23 speech". */
function Moments({
  hit,
  organization,
  focusable,
}: {
  hit: SearchHit;
  organization: Organization;
  focusable: boolean;
}) {
  const { t } = useTranslation();
  if (hit.segments.length === 0) return null;
  return (
    <ul className="mt-1.5 flex flex-wrap gap-1" aria-label={t("search.moments")}>
      {hit.segments.map((segment) => {
        const time = formatDuration(segment.start_ms);
        const kind = t(`search.segmentKinds.${segment.kind}`);
        return (
          <li key={segment.id}>
            <Link
              to="/app/$orgSlug/assets/$assetId"
              params={{ orgSlug: organization.slug, assetId: hit.asset_id }}
              search={momentSearch(segment.start_ms)}
              tabIndex={focusable ? 0 : -1}
              title={segment.text}
              aria-label={t("search.openMoment", { time, kind, name: hit.asset.name })}
              className="inline-flex items-center gap-1 rounded-md bg-hover px-2 py-0.5 text-xs text-body hover:text-ink"
            >
              <span className="font-medium tabular-nums">{time}</span>
              {kind}
            </Link>
          </li>
        );
      })}
    </ul>
  );
}

/** Percentage of a match; a stronger green is a nearer match. */
function MatchScore({ percent }: { percent: number }) {
  const { t } = useTranslation();
  return (
    <span
      className={`shrink-0 rounded-md px-1.5 text-xs font-semibold tabular-nums ${matchGroup(percent).tone}`}
    >
      <span aria-hidden>{t("search.percentShort", { percent })}</span>
      <span className="sr-only">{t("search.percent", { percent })}</span>
    </span>
  );
}

/** One result with the evidence for why it matched. */
function HitTile({
  hit,
  percent,
  reason = "",
  organization,
  focusable,
}: {
  hit: SearchHit;
  percent?: number;
  reason?: string;
  organization: Organization;
  focusable: boolean;
}) {
  const { t } = useTranslation();
  const canDownload = useCanDownload(organization);
  const fields = hit.matched_fields.map((field) => t(`search.fields.${field}`));
  return (
    <AssetTile
      asset={hit.asset}
      organization={organization}
      focusable={focusable}
      download={canDownload}
      aside={percent !== undefined && <MatchScore percent={percent} />}
    >
      {reason ? (
        <p className="mt-0.5 line-clamp-3 text-xs text-muted" title={reason}>
          {reason}
        </p>
      ) : (
        fields.length > 0 && (
          <p className="mt-0.5 truncate text-xs text-muted">
            {t("search.matched", { fields: fields.join(", ") })}
          </p>
        )
      )}
      <Moments hit={hit} organization={organization} focusable={focusable} />
    </AssetTile>
  );
}
