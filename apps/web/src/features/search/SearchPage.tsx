import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { Link, useNavigate, useParams, useSearch } from "@tanstack/react-router";
import { SearchX, X } from "lucide-react";
import { type ReactNode, useState } from "react";
import { useTranslation } from "react-i18next";

import {
  Alert,
  Button,
  Card,
  Field,
  Input,
  PageHeader,
  Select,
  Spinner,
} from "../../components/ui";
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
import { SearchBox } from "./SearchBox";

const PAGE_SIZE = 48;
const MATCHES_FRESH_MS = 60_000;
const GOOD_MATCH = 70; // percent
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
  return <Search organization={organization} params={params} />;
}

/** The search form, the filters, the results and the assistant. */
function Search({ organization, params }: { organization: Organization; params: SearchParams }) {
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
    <>
      <PageHeader title={t("search.title")} />
      <div className="grid gap-6 xl:grid-cols-[minmax(0,1fr)_24rem]">
        <div className="min-w-0 space-y-4">
          <SearchBox
            key={params.q ?? ""}
            initial={params.q}
            autoFocus
            onSearch={(text) => {
              show({ ...params, q: text || undefined });
            }}
          />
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
        {features.data?.assistant && <AssistantPanel organization={organization} />}
      </div>
    </>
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
    <fieldset className="grid grid-cols-2 gap-3 sm:grid-cols-4">
      <legend className="sr-only">{t("search.filters")}</legend>
      <Field label={t("search.mediaLabel")}>
        {(id) => (
          <Select
            id={id}
            value={params.media ?? ""}
            onChange={(event) => {
              onChange({ ...params, media: MEDIA.find((item) => item === event.target.value) });
            }}
          >
            <option value="">{t("search.media.any")}</option>
            {MEDIA.map((item) => (
              <option key={item} value={item}>
                {t(`search.media.${item}`)}
              </option>
            ))}
          </Select>
        )}
      </Field>
      <Field label={t("search.orientationLabel")}>
        {(id) => (
          <Select
            id={id}
            value={params.orientation ?? ""}
            onChange={(event) => {
              onChange({
                ...params,
                orientation: ORIENTATIONS.find((item) => item === event.target.value),
              });
            }}
          >
            <option value="">{t("search.orientation.any")}</option>
            {ORIENTATIONS.map((item) => (
              <option key={item} value={item}>
                {t(`search.orientation.${item}`)}
              </option>
            ))}
          </Select>
        )}
      </Field>
      <Field label={t("search.from")}>
        {(id) => (
          <Input
            id={id}
            type="date"
            value={params.from ?? ""}
            max={params.to}
            onChange={(event) => {
              onChange({ ...params, from: event.target.value || undefined });
            }}
          />
        )}
      </Field>
      <Field label={t("search.to")}>
        {(id) => (
          <Input
            id={id}
            type="date"
            value={params.to ?? ""}
            min={params.from}
            onChange={(event) => {
              onChange({ ...params, to: event.target.value || undefined });
            }}
          />
        )}
      </Field>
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
      <Card>
        <p className="text-sm text-neutral-600 dark:text-neutral-300">{t("search.hint")}</p>
      </Card>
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
    <section aria-label={t("search.results")} className="space-y-4">
      <AppliedFilterChips
        result={first}
        onRemove={(name) => {
          onChange(withoutFilter(first.query, first.filters, name));
        }}
      />
      {first.mode === "keyword" && !comparable && (
        <Alert tone="info">{t("search.keywordMode")}</Alert>
      )}
      {comparing && <Alert tone="info">{t("search.comparing")}</Alert>}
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

/** Assets that fit the search, with the percentage and the reason of the AI model. */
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
      <p className="text-sm text-neutral-600 dark:text-neutral-300">
        {matches.complete
          ? t("search.comparedAll", { count })
          : t("search.comparedNear", { count })}{" "}
        {t("search.matchingPrivacy")}
      </p>
      {matches.matches.length === 0 ? (
        <NoResults result={result} />
      ) : (
        <AssetGrid
          items={matches.matches.map((match) => ({ ...match, id: match.hit.asset_id }))}
          label={t("search.results")}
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
      )}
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
        <h2 className="text-lg font-semibold">{t("search.others")}</h2>
        {children}
      </div>
    );
  }
  return (
    <div className="flex justify-center">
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

/** Chips for the applied filters; removing one repeats the search without it. */
function AppliedFilterChips({
  result,
  onRemove,
}: {
  result: SearchOut;
  onRemove: (name: FilterName) => void;
}) {
  const { t, i18n } = useTranslation();
  const labels = filterLabels(result, t, i18n.language);
  if (labels.length === 0) return null;
  return (
    <ul aria-label={t("search.appliedFilters")} className="flex flex-wrap gap-2">
      {labels.map(([name, label]) => (
        <li
          key={name}
          className="inline-flex items-center gap-1 rounded-full bg-indigo-50 py-1 pl-3 pr-1 text-sm text-indigo-900 ring-1 ring-indigo-200 dark:bg-indigo-950 dark:text-indigo-100 dark:ring-indigo-800"
        >
          <span>{label}</span>
          {result.parsed.includes(name) && (
            <span className="text-xs text-indigo-700 dark:text-indigo-300">
              {t("search.fromYourWords")}
            </span>
          )}
          <button
            type="button"
            className="rounded-full p-1 hover:bg-indigo-100 focus-visible:outline-2 focus-visible:outline-indigo-600 dark:hover:bg-indigo-900"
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
    <Card>
      <div className="flex flex-col items-center gap-3 py-8 text-center">
        <SearchX aria-hidden className="size-10 text-neutral-400" />
        <h2 className="text-lg font-semibold">{t("search.noResults")}</h2>
        <p className="max-w-md text-sm text-neutral-600 dark:text-neutral-300">
          {labels.length > 0
            ? t("search.noResultsFilters", { filters: labels.join(", ") })
            : t("search.noResultsWords")}
        </p>
      </div>
    </Card>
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
    <ul className="mt-1 flex flex-wrap gap-1 px-1" aria-label={t("search.moments")}>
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
              className="inline-flex items-center gap-1 rounded-full bg-indigo-50 px-2 py-0.5 text-xs text-indigo-700 hover:bg-indigo-100 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-indigo-600 dark:bg-indigo-950 dark:text-indigo-300 dark:hover:bg-indigo-900"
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

/** Percentage of a match, with the reason below it. */
function MatchScore({ percent, reason }: { percent: number; reason: string }) {
  const { t } = useTranslation();
  const tone =
    percent >= GOOD_MATCH
      ? "bg-green-50 text-green-800 ring-green-200 dark:bg-green-950 dark:text-green-200 dark:ring-green-900"
      : "bg-neutral-100 text-neutral-700 ring-neutral-200 dark:bg-neutral-800 dark:text-neutral-200 dark:ring-neutral-700";
  return (
    <div className="mt-1 space-y-1 px-1 text-xs">
      <p
        className={`inline-block rounded-full px-2 py-0.5 font-semibold tabular-nums ring-1 ${tone}`}
      >
        {t("search.percent", { percent })}
      </p>
      {reason && (
        <p className="line-clamp-3 text-neutral-600 dark:text-neutral-300" title={reason}>
          {reason}
        </p>
      )}
    </div>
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
    >
      {percent !== undefined && <MatchScore percent={percent} reason={reason} />}
      {fields.length > 0 && (
        <p className="truncate px-1 text-xs text-neutral-500">
          {t("search.matched", { fields: fields.join(", ") })}
        </p>
      )}
      <Moments hit={hit} organization={organization} focusable={focusable} />
    </AssetTile>
  );
}
