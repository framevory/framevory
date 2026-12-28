import { createMemoryHistory } from "@tanstack/react-router";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { App } from "../../app/App";
import { assetOut, mockApi, ORGANIZATION, USER } from "../../test/mockApi";

const ORG = `/api/v1/orgs/${ORGANIZATION.id}`;
const OTHER = { ...ORGANIZATION, id: "0190a000-0000-7000-8000-000000000009", slug: "agency" };
const BEACH = assetOut("0190a000-0000-7000-8000-0000000000a1", "beach.jpg", "ready");
const CONVERSATION = "0190a000-0000-7000-8000-0000000000f1";
const TITLE = "Ask about your library";

/** Render a page of a member with the assistant on or off. */
function renderAt(path: string, assistant = true) {
  const features = () => Response.json({ semantic: true, matching: false, assistant });
  const files = () => Response.json({ items: [BEACH], next_cursor: null });
  const calls = mockApi({
    "GET /api/v1/me": () => Response.json(USER),
    "GET /api/v1/orgs": () => Response.json([ORGANIZATION, { ...OTHER, name: "Agency" }]),
    [`GET ${ORG}/search/features`]: features,
    [`GET /api/v1/orgs/${OTHER.id}/search/features`]: features,
    [`GET ${ORG}/assets`]: files,
    [`GET /api/v1/orgs/${OTHER.id}/assets`]: files,
    [`POST ${ORG}/assistant`]: () =>
      Response.json({
        conversation_id: CONVERSATION,
        answer: `I found [asset:${BEACH.id}].`,
        assets: [BEACH],
        results: [],
      }),
    [`DELETE ${ORG}/assistant/conversations/${CONVERSATION}`]: () =>
      new Response(null, { status: 204 }),
  });
  const history = createMemoryHistory({ initialEntries: [path] });
  render(<App history={history} />);
  return { calls, history };
}

/** Open the assistant and ask one question. */
async function ask() {
  fireEvent.click(await screen.findByRole("button", { name: "Assistant" }));
  fireEvent.change(screen.getByLabelText("Question"), {
    target: { value: "Where is the beach?" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Ask" }));
  return within(await screen.findByRole("list", { name: "Cited assets" })).getByRole("link");
}

afterEach(() => {
  vi.unstubAllGlobals();
  sessionStorage.clear();
});

describe("AssistantPanel", () => {
  it("is closed until the member opens it from the bar of the library", async () => {
    renderAt("/app/studio/library");
    const button = await screen.findByRole("button", { name: "Assistant" });
    expect(button).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByRole("complementary", { name: TITLE })).not.toBeInTheDocument();
    fireEvent.click(button);
    const panel = screen.getByRole("complementary", { name: TITLE });
    expect(button).toHaveAttribute("aria-expanded", "true");
    expect(within(panel).getByLabelText("Question")).toHaveFocus();
    fireEvent.click(within(panel).getByRole("button", { name: "Close" }));
    expect(panel).not.toBeInTheDocument();
    expect(button).toHaveFocus();
  });

  it("answers with links to the cited assets", async () => {
    const { calls } = renderAt("/app/studio/library");
    expect(await ask()).toHaveAttribute("href", `/app/studio/assets/${BEACH.id}`);
    expect(screen.getByText("Where is the beach?")).toBeInTheDocument();
    const asked = calls.find((request) => request.url.endsWith("/assistant"));
    expect(await asked?.json()).toEqual({ message: "Where is the beach?" });
  });

  it("keeps the conversation while the member opens a cited file and comes back", async () => {
    const { history } = renderAt("/app/studio/library");
    fireEvent.click(await ask());
    await waitFor(() => {
      expect(screen.queryByRole("complementary", { name: TITLE })).not.toBeInTheDocument();
    });
    history.back();
    expect(await screen.findByRole("complementary", { name: TITLE })).toBeInTheDocument();
    expect(screen.getByText("Where is the beach?")).toBeInTheDocument();
  });

  it("starts empty in another organization", async () => {
    const { history } = renderAt("/app/studio/library");
    await ask();
    history.push("/app/agency/library");
    await waitFor(() => {
      expect(screen.queryByText("Where is the beach?")).not.toBeInTheDocument();
    });
    expect(await screen.findByLabelText("Question")).toHaveValue("");
  });

  it("deletes the conversation", async () => {
    renderAt("/app/studio/library");
    await ask();
    fireEvent.click(screen.getByRole("button", { name: "Clear conversation" }));
    await waitFor(() => {
      expect(screen.queryByText("Where is the beach?")).not.toBeInTheDocument();
    });
  });

  it("opens as a dialog on a small screen and closes when a cited file opens", async () => {
    vi.stubGlobal("matchMedia", () => ({
      matches: false,
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
    }));
    renderAt("/app/studio/library");
    fireEvent.click(await ask());
    await waitFor(() => {
      expect(screen.queryByRole("dialog", { name: TITLE })).not.toBeInTheDocument();
    });
  });

  it("has no button without an assistant model", async () => {
    const { calls } = renderAt("/app/studio/library", false);
    await waitFor(() => {
      expect(calls.some((request) => request.url.endsWith("/search/features"))).toBe(true);
    });
    await screen.findByRole("search");
    expect(screen.queryByRole("button", { name: "Assistant" })).not.toBeInTheDocument();
  });
});
