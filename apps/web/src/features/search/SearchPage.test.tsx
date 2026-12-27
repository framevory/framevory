import { createMemoryHistory } from "@tanstack/react-router";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { App } from "../../app/App";
import { assetOut, mockApi, ORGANIZATION, problem, USER } from "../../test/mockApi";
import { expectAccessible } from "../../test/axe";
import { recallOrder } from "./resultOrder";
import { type AppliedFilters, answerParts, searchParams, withoutFilter } from "./search";

const ORG = `/api/v1/orgs/${ORGANIZATION.id}`;
const BEACH = assetOut("0190a000-0000-7000-8000-000000000101", "beach.jpg", "ready");
const WALK = assetOut("0190a000-0000-7000-8000-000000000102", "walk.jpg", "ready");
const APPLIED: AppliedFilters = {
  media: "image",
  orientation: "portrait",
  captured_from: "2024-01-01",
  captured_to: "2024-12-31",
  source_ids: [],
  favorites: false,
};

/** Return a search answer like the API does. */
function searchOut(overrides: Record<string, unknown> = {}) {
  return {
    hits: [
      {
        asset_id: WALK.id,
        score: 0,
        matched_fields: [],
        summary: null,
        segments: [],
        asset: WALK,
      },
    ],
    next_cursor: null,
    mode: "filters",
    query: "",
    filters: APPLIED,
    parsed: ["captured", "orientation", "media"],
    ...overrides,
  };
}

/** Render a page with a search handler; the assistant and the matching are off by default. */
function renderAt(
  path: string,
  answer: () => Response,
  assistant = false,
  matches?: () => Response,
  semantic = true,
  admin = false,
) {
  const calls = mockApi({
    "GET /api/v1/me": () => Response.json({ ...USER, is_instance_admin: admin }),
    "GET /api/v1/orgs": () => Response.json([ORGANIZATION]),
    [`GET ${ORG}/search/features`]: () =>
      Response.json({ semantic, matching: matches !== undefined, assistant }),
    [`POST ${ORG}/search`]: answer,
    [`POST ${ORG}/search/matches`]: matches ?? (() => problem(409, "ai_not_configured")),
    [`POST ${ORG}/assistant`]: () =>
      Response.json({
        conversation_id: "0190a000-0000-7000-8000-0000000000f1",
        answer: `I found [asset:${BEACH.id}].`,
        assets: [BEACH],
        results: [],
      }),
    [`GET ${ORG}/assets`]: () => Response.json({ items: [BEACH], next_cursor: null }),
  });
  render(<App history={createMemoryHistory({ initialEntries: [path] })} />);
  return calls;
}

/** Return the decoded bodies of the search requests. */
async function searchBodies(calls: Request[]): Promise<Record<string, unknown>[]> {
  const requests = calls.filter((request) => request.url.endsWith("/search"));
  return Promise.all(
    requests.map(async (request) => (await request.clone().json()) as Record<string, unknown>),
  );
}

describe("search helpers", () => {
  it("keeps only valid address parameters", () => {
    expect(
      searchParams({
        q: " ",
        media: "audio",
        orientation: "square",
        from: "2024-1-1",
        to: "2024-02-01",
      }),
    ).toEqual({
      q: undefined,
      media: undefined,
      orientation: "square",
      from: undefined,
      to: "2024-02-01",
    });
  });

  it("removes one applied filter and keeps the others", () => {
    expect(withoutFilter("beach", APPLIED, "captured")).toEqual({
      q: "beach",
      media: "image",
      orientation: "portrait",
      from: undefined,
      to: undefined,
    });
  });

  it("splits answers into text and citations", () => {
    expect(answerParts(`See [asset:${BEACH.id.toUpperCase()}] now`)).toEqual([
      { text: "See " },
      { assetId: BEACH.id },
      { text: " now" },
    ]);
  });
});

describe("search page", () => {
  it("shows parsed filters as chips and searches again without a removed one", async () => {
    const calls = renderAt("/app/studio/search?q=vertical%20photos%20from%202024", () =>
      Response.json(searchOut()),
    );
    const chips = await screen.findByRole("list", { name: "Applied filters" });
    expect(within(chips).getByText("Vertical")).toBeInTheDocument();
    expect(within(chips).getAllByText("from your words")).toHaveLength(3);
    expect(screen.getByRole("link", { name: "walk.jpg" })).toHaveAttribute(
      "href",
      `/app/studio/assets/${WALK.id}?q=vertical+photos+from+2024&in=search`,
    );
    expect(screen.getByRole("searchbox", { name: "Search the library" })).toHaveValue(
      "vertical photos from 2024",
    );
    fireEvent.click(screen.getByRole("button", { name: "Remove the filter Vertical" }));
    await waitFor(async () => {
      const bodies = await searchBodies(calls);
      expect(bodies.at(-1)).toMatchObject({
        query: "",
        filters: { media: "image", captured_from: "2024-01-01", captured_to: "2024-12-31" },
      });
      expect((bodies.at(-1)?.filters as Record<string, unknown>).orientation).toBeUndefined();
    });
    expect((await searchBodies(calls))[0]).toMatchObject({ query: "vertical photos from 2024" });
    await expectAccessible();
  });

  it("explains keyword mode and an empty result", async () => {
    renderAt("/app/studio/search?q=xylophone&media=video", () =>
      Response.json(
        searchOut({
          hits: [],
          mode: "keyword",
          query: "xylophone",
          filters: {
            ...APPLIED,
            orientation: null,
            captured_from: null,
            captured_to: null,
            media: "video",
          },
          parsed: [],
        }),
      ),
    );
    expect(await screen.findByText("No assets match your search.")).toBeInTheDocument();
    expect(screen.getByText(/Only word matches are shown/)).toBeInTheDocument();
    expect(
      screen.getByText("Applied filters: Videos. Remove a filter or use other words."),
    ).toBeInTheDocument();
    expect(screen.getByLabelText("Type")).toHaveValue("video");
  });

  it("shows percentages and reasons, and other results on request", async () => {
    const [walk] = searchOut().hits;
    const beach = { ...walk, asset_id: BEACH.id, asset: BEACH };
    const calls = renderAt(
      "/app/studio/search?q=platja",
      () => Response.json(searchOut({ hits: [walk], mode: "keyword", query: "platja" })),
      false,
      () =>
        Response.json({
          matches: [{ hit: beach, percent: 95, reason: "Mostra una platja amb onades." }],
          compared: [BEACH.id],
          complete: false,
        }),
    );
    expect(await screen.findByText("95% match")).toBeInTheDocument();
    expect(screen.getByText("Mostra una platja amb onades.")).toBeInTheDocument();
    expect(screen.queryByText(/Only word matches are shown/)).not.toBeInTheDocument();
    expect(screen.queryByText(/Search can miss files/)).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "walk.jpg" })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Show results without a percentage" }));
    expect(screen.getByRole("link", { name: "walk.jpg" })).toBeInTheDocument();
    const request = calls.find((call) => call.url.endsWith("/search/matches"));
    expect(await request?.json()).toMatchObject({ query: "platja", parse_query: true });
    expect(recallOrder(ORGANIZATION.id, { q: "platja" })).toEqual([BEACH.id, WALK.id]);
    expect(recallOrder(ORGANIZATION.id, { q: "walk" })).toEqual([]);
    await expectAccessible();
  });

  it("puts the matches in groups by their percentage", async () => {
    const [walk] = searchOut().hits;
    const match = (index: number, percent: number) => {
      const asset = assetOut(
        `0190a000-0000-7000-8000-00000000020${String(index)}`,
        `${String(percent)}.jpg`,
        "ready",
      );
      return { hit: { ...walk, asset_id: asset.id, asset }, percent, reason: "It fits." };
    };
    renderAt(
      "/app/studio/search?q=platja",
      () => Response.json(searchOut({ mode: "keyword", query: "platja" })),
      false,
      () =>
        Response.json({
          matches: [match(1, 80), match(2, 79), match(3, 50)],
          compared: [WALK.id],
          complete: true,
        }),
    );
    const names = (group: string) =>
      within(screen.getByRole("grid", { name: group }))
        .getAllByRole("link", { name: /^\d+\.jpg$/ })
        .map((link) => link.textContent);
    await screen.findByText("80% match");
    expect(names("Strong match")).toEqual(["80.jpg"]);
    expect(names("Possible match")).toEqual(["79.jpg", "50.jpg"]);
    expect(screen.queryByRole("grid", { name: "Weak match" })).not.toBeInTheDocument();
  });

  it.each([true, false])(
    "warns when the AI model alone misses files (admin: %s)",
    async (admin) => {
      renderAt(
        "/app/studio/search?q=platja",
        () => Response.json(searchOut({ mode: "keyword", query: "platja" })),
        false,
        () => Response.json({ matches: [], compared: [WALK.id], complete: false }),
        false,
        admin,
      );
      const warning = await screen.findByText(/Search can miss files/);
      const name = "Add an embedding model or increase the number of files.";
      if (admin) {
        expect(screen.getByRole("link", { name })).toHaveAttribute("href", "/admin/providers");
      } else {
        expect(warning).toHaveTextContent("Ask an instance admin");
      }
    },
  );

  it("keeps the results when the comparison fails", async () => {
    renderAt(
      "/app/studio/search?q=walk",
      () => Response.json(searchOut({ mode: "keyword", query: "walk" })),
      false,
      () => problem(503, "ai_unavailable"),
    );
    expect(await screen.findByText(/did not compare your search/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "walk.jpg" })).toBeInTheDocument();
  });

  it("links the matching moments of a video to its times", async () => {
    const talk = { ...assetOut(WALK.id, "talk.mp4", "ready"), media_type: "video/mp4" };
    renderAt("/app/studio/search?q=lighthouse", () =>
      Response.json(
        searchOut({
          hits: [
            {
              asset_id: talk.id,
              score: 0.03,
              matched_fields: ["speech", "semantic"],
              summary: null,
              segments: [
                {
                  id: "0190a000-0000-7000-8000-000000000501",
                  kind: "speech",
                  start_ms: 83_400,
                  end_ms: 90_000,
                  text: "Hello from the lighthouse.",
                  keyframe_url: null,
                },
              ],
              asset: { ...talk, duration_ms: 125_000 },
            },
          ],
          mode: "hybrid",
          query: "lighthouse",
          filters: {
            ...APPLIED,
            orientation: null,
            captured_from: null,
            captured_to: null,
            media: null,
          },
          parsed: [],
        }),
      ),
    );
    const moment = await screen.findByRole("link", { name: "Open talk.mp4 at 1:23, speech" });
    expect(moment).toHaveAttribute(
      "href",
      `/app/studio/assets/${talk.id}?q=lighthouse&in=search&t=83`,
    );
    expect(moment).toHaveAttribute("title", "Hello from the lighthouse.");
    expect(screen.getByText("Matches: speech, meaning")).toBeInTheDocument();
    expect(screen.getByText("2:05")).toBeInTheDocument();
  });

  it("starts a search from the library", async () => {
    const calls = renderAt("/app/studio", () => Response.json(searchOut({ parsed: [] })));
    fireEvent.change(await screen.findByRole("searchbox", { name: "Search the library" }), {
      target: { value: "beach" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Search" }));
    expect(await screen.findByRole("heading", { name: "Search" })).toBeInTheDocument();
    await waitFor(async () => {
      expect((await searchBodies(calls)).at(-1)).toMatchObject({ query: "beach" });
    });
  });

  it("asks the assistant and links the cited assets", async () => {
    const calls = renderAt("/app/studio/search", () => Response.json(searchOut()), true);
    fireEvent.change(await screen.findByLabelText("Question"), {
      target: { value: "Where is the beach?" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Ask" }));
    const links = await screen.findAllByRole("link", { name: "beach.jpg" });
    expect(links.map((link) => link.getAttribute("href"))).toEqual([
      `/app/studio/assets/${BEACH.id}`,
      `/app/studio/assets/${BEACH.id}`,
    ]);
    expect(screen.getByText("Where is the beach?")).toBeInTheDocument();
    expect(screen.getByRole("list", { name: "Cited assets" })).toBeInTheDocument();
    const asked = calls.find((request) => request.url.endsWith("/assistant"));
    expect(await asked?.json()).toEqual({ message: "Where is the beach?" });
    expect(calls.some((request) => request.url.endsWith("/search"))).toBe(false);
  });
});
