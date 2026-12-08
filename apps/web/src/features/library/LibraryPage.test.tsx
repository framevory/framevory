import { createMemoryHistory } from "@tanstack/react-router";
import { fireEvent, render, screen } from "@testing-library/react";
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
function renderLibrary(
  role: string,
  assets: ReturnType<typeof asset>[],
  handlers: Parameters<typeof mockApi>[0] = {},
) {
  const calls = mockApi({
    "GET /api/v1/me": () => Response.json(USER),
    "GET /api/v1/orgs": () => Response.json([{ ...ORGANIZATION, role }]),
    [`GET ${ASSETS}`]: () => Response.json({ items: assets, next_cursor: null }),
    ...handlers,
  });
  render(<App history={createMemoryHistory({ initialEntries: ["/app/studio"] })} />);
  return calls;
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

  it("uploads a chosen file and shows when it is done", async () => {
    const uploads = `/api/v1/orgs/${ORGANIZATION.id}/uploads`;
    const upload = {
      id: "0190a000-0000-7000-8000-0000000000aa",
      name: "beach.jpg",
      size: 5,
      status: "open",
      part_size: 8388608,
      part_count: 1,
      received_parts: [],
      asset_id: null,
      error_code: null,
      expires_at: "2026-12-09T10:00:00Z",
    };
    const calls = renderLibrary("editor", [], {
      [`POST ${uploads}`]: () => Response.json(upload, { status: 201 }),
      [`PUT ${uploads}/${upload.id}/parts/1`]: () => new Response(null, { status: 204 }),
      [`POST ${uploads}/${upload.id}/complete`]: () =>
        Response.json({ ...upload, status: "verifying" }, { status: 202 }),
      [`GET ${uploads}/${upload.id}`]: () => Response.json({ ...upload, status: "completed" }),
    });
    const file = new File(["hello"], "beach.jpg", { type: "image/jpeg" });
    fireEvent.change(await screen.findByLabelText("Choose files to upload"), {
      target: { files: [file] },
    });
    expect(await screen.findByText("Uploaded")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Uploads" })).toBeInTheDocument();
    expect(calls.some((request) => request.method === "PUT")).toBe(true);
  });
});
