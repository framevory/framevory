import { createMemoryHistory } from "@tanstack/react-router";
import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { App } from "../../app/App";
import { mockApi, ORGANIZATION, USER } from "../../test/mockApi";

const ASSETS = `/api/v1/orgs/${ORGANIZATION.id}/assets`;

/** Return an asset as the API describes it. */
function asset(id: string, name: string, status: string) {
  return {
    id,
    source_id: "0190a000-0000-7000-8000-0000000000cc",
    name,
    media_type: "image/jpeg",
    size: 2048,
    status,
    modified_at: null,
    created_at: "2026-12-08T10:00:00Z",
    updated_at: "2026-12-08T10:00:00Z",
  };
}

/** Render the library of the test organization with a role. */
function renderLibrary(role: string, assets: ReturnType<typeof asset>[]) {
  mockApi({
    "GET /api/v1/me": () => Response.json(USER),
    "GET /api/v1/orgs": () => Response.json([{ ...ORGANIZATION, role }]),
    [`GET ${ASSETS}`]: () => Response.json({ items: assets, next_cursor: null }),
  });
  render(<App history={createMemoryHistory({ initialEntries: ["/app/studio"] })} />);
}

describe("library", () => {
  it("lists assets with download links", async () => {
    renderLibrary("editor", [
      asset("0190a000-0000-7000-8000-000000000101", "beach.jpg", "ready"),
      asset("0190a000-0000-7000-8000-000000000102", "gone.jpg", "missing"),
    ]);
    expect(await screen.findByText("beach.jpg")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Download beach.jpg" })).toHaveAttribute(
      "href",
      `${ASSETS}/0190a000-0000-7000-8000-000000000101/download`,
    );
    expect(screen.queryByRole("link", { name: "Download gone.jpg" })).not.toBeInTheDocument();
    expect(screen.getByText("Missing")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Upload" })).toBeInTheDocument();
  });

  it("hides uploads from viewers", async () => {
    renderLibrary("viewer", []);
    expect(await screen.findByText("Your library is empty")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Upload" })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Sources" })).not.toBeInTheDocument();
  });
});
