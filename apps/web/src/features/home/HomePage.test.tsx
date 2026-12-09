import { createMemoryHistory } from "@tanstack/react-router";
import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { App } from "../../app/App";
import {
  assetOut,
  collectionOut,
  eventOut,
  mockApi,
  ORGANIZATION,
  POLICIES,
  USER,
} from "../../test/mockApi";
import { expectAccessible } from "../../test/axe";

const ORG = `/api/v1/orgs/${ORGANIZATION.id}`;
const HOME = {
  recent: [assetOut("0190a000-0000-7000-8000-000000000101", "beach.jpg", "ready")],
  favorites: [assetOut("0190a000-0000-7000-8000-000000000102", "walk.jpg", "ready")],
  collections: [collectionOut("0190a000-0000-7000-8000-0000000000c1", "Launch")],
  events: [eventOut("0190a000-0000-7000-8000-0000000000e2", "Summer party")],
  suggestion_count: 2,
};

/** Render the home page of the test organization for a role. */
function renderHome(role: string) {
  mockApi({
    "GET /api/v1/me": () => Response.json(USER),
    "GET /api/v1/orgs": () => Response.json([{ ...ORGANIZATION, role }]),
    [`GET ${ORG}/policies`]: () => Response.json(POLICIES),
    [`GET ${ORG}/home`]: () => Response.json(HOME),
  });
  render(<App history={createMemoryHistory({ initialEntries: ["/app/studio"] })} />);
}

describe("home", () => {
  it("shows recent work, favorites, collections and events", async () => {
    renderHome("viewer");
    expect(await screen.findByRole("heading", { name: "Recently added" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "beach.jpg" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "walk.jpg" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Launch" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Summer party" })).toBeInTheDocument();
    expect(screen.getByRole("searchbox")).toBeInTheDocument();
    expect(screen.queryByText(/possible events/)).not.toBeInTheDocument();
    await expectAccessible();
  });

  it("asks editors to review suggested events", async () => {
    renderHome("editor");
    expect(await screen.findByText("Framevory found 2 possible events.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Review suggestions" })).toHaveAttribute(
      "href",
      "/app/studio/events?status=suggested",
    );
    expect(screen.getByRole("button", { name: "Upload" })).toBeInTheDocument();
  });
});
