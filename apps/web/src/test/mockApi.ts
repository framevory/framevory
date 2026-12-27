import { vi } from "vitest";

import type { Schemas } from "../lib/api/client";

type Handler = (request: Request) => Response | Promise<Response>;

/** Replace fetch with handlers keyed by "METHOD /path"; unknown calls answer 404. */
export function mockApi(handlers: Record<string, Handler>) {
  const calls: Request[] = [];
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const request = input instanceof Request ? input : new Request(input, init);
    calls.push(request.clone());
    const handler = handlers[`${request.method} ${new URL(request.url).pathname}`];
    if (handler) return handler(request);
    return Response.json({ code: "not_found", detail: "Not found" }, { status: 404 });
  });
  vi.stubGlobal("fetch", fetchMock);
  return calls;
}

/** Return a problem response like the API does. */
export function problem(status: number, code: string): Response {
  return Response.json(
    { status, code, detail: code },
    { status, headers: { "Content-Type": "application/problem+json" } },
  );
}

export const USER = {
  id: "0190a000-0000-7000-8000-000000000001",
  email: "ada@example.com",
  display_name: "Ada",
  is_instance_admin: false,
};

export const ORGANIZATION = {
  id: "0190a000-0000-7000-8000-000000000002",
  name: "Studio",
  slug: "studio",
  role: "admin",
  created_at: "2026-12-01T10:00:00Z",
  suspended: false,
};

/** Return an asset as the API lists it. */
export function assetOut(id: string, name: string, status: string) {
  return {
    id,
    source_id: "0190a000-0000-7000-8000-0000000000cc",
    name,
    media_type: "image/jpeg",
    size: 2048,
    sha256: null,
    status,
    error_code: null as string | null,
    width: null as number | null,
    height: null as number | null,
    duration_ms: null as number | null,
    captured_at: null as string | null,
    thumbnail_url: null as string | null,
    preview_url: null as string | null,
    proxy_url: null as string | null,
    collections: [] as Schemas["CollectionRef"][],
    modified_at: null,
    created_at: "2026-12-08T10:00:00Z",
    updated_at: "2026-12-08T10:00:00Z",
  };
}

export const POLICIES = {
  sharing_enabled: true,
  share_password_required: true,
  share_max_days: 30,
  viewer_downloads: true,
  people_tags_enabled: false,
};

/** Return a collection as the API lists it. */
export function collectionOut(id: string, name: string, change: Record<string, unknown> = {}) {
  return {
    id,
    name,
    description: "",
    color: "blue",
    restricted: false,
    asset_count: 0,
    cover_urls: [] as string[],
    can_manage: true,
    created_at: "2026-12-08T10:00:00Z",
    updated_at: "2026-12-08T10:00:00Z",
    ...change,
  };
}

/** Return an event as the API lists it. */
export function eventOut(id: string, name: string, change: Record<string, unknown> = {}) {
  return {
    id,
    name,
    description: "",
    status: "confirmed",
    origin: "manual",
    starts_at: "2026-07-01T10:00:00Z" as string | null,
    ends_at: "2026-07-03T18:00:00Z" as string | null,
    asset_count: 3,
    cover_url: null as string | null,
    can_delete: true,
    created_at: "2026-12-08T10:00:00Z",
    ...change,
  };
}

/** Return one update as the API lists it. */
export function updateRunOut(change: Partial<Schemas["UpdateRunOut"]> = {}) {
  return {
    id: "0190a000-0000-7000-8000-0000000000d1",
    trigger: "button",
    from_version: "0.1.0-beta.3",
    to_version: "0.1.0-beta.4",
    state: "succeeded",
    step: "done",
    started_by: "Ada",
    created_at: "2026-12-29T10:12:00Z",
    finished_at: "2026-12-29T10:14:00Z",
    ...change,
  } satisfies Schemas["UpdateRunOut"];
}

/** Return the update page of a server that runs the version before the newest one. */
export function updatesOut(change: Partial<Schemas["UpdatesOut"]> = {}): Schemas["UpdatesOut"] {
  return {
    current_version: "0.1.0-beta.3",
    button: true,
    check_locked: false,
    check: true,
    automatic: false,
    hour: 3,
    time_zone: "UTC",
    checked_at: "2026-12-30T08:00:00Z",
    check_failed: false,
    needs_password: true,
    available: {
      version: "0.1.0-beta.4",
      highlights: ["Search finds words inside pictures."],
      page_url: "https://github.com/framevory/framevory/releases/tag/v0.1.0-beta.4",
      published_at: "2026-12-30T07:00:00Z",
    },
    active: null,
    failure: null,
    history: [],
    ...change,
  };
}
