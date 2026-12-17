import { createMemoryHistory } from "@tanstack/react-router";
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { App } from "../../app/App";
import { assetOut, mockApi, ORGANIZATION, USER } from "../../test/mockApi";
import { expectAccessible } from "../../test/axe";

const ASSETS = `/api/v1/orgs/${ORGANIZATION.id}/assets`;

/** Render the library of the test organization with a role. */
function renderLibrary(
  role: string,
  assets: ReturnType<typeof assetOut>[],
  handlers: Parameters<typeof mockApi>[0] = {},
) {
  const calls = mockApi({
    "GET /api/v1/me": () => Response.json(USER),
    "GET /api/v1/orgs": () => Response.json([{ ...ORGANIZATION, role }]),
    [`GET ${ASSETS}`]: () => Response.json({ items: assets, next_cursor: null }),
    ...handlers,
  });
  render(<App history={createMemoryHistory({ initialEntries: ["/app/studio/library"] })} />);
  return calls;
}

describe("library", () => {
  it("lists assets with download links", async () => {
    renderLibrary("editor", [
      assetOut("0190a000-0000-7000-8000-000000000101", "beach.jpg", "ready"),
      assetOut("0190a000-0000-7000-8000-000000000102", "gone.jpg", "missing"),
    ]);
    expect(await screen.findByText("beach.jpg")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Download beach.jpg" })).toHaveAttribute(
      "href",
      `${ASSETS}/0190a000-0000-7000-8000-000000000101/download`,
    );
    expect(screen.queryByRole("link", { name: "Download gone.jpg" })).not.toBeInTheDocument();
    expect(screen.getByText("Missing")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Upload" })).toBeInTheDocument();
    await expectAccessible();
  });

  it("shows thumbnails that open the asset page", async () => {
    const id = "0190a000-0000-7000-8000-000000000101";
    renderLibrary("viewer", [
      { ...assetOut(id, "beach.jpg", "ready"), thumbnail_url: `${ASSETS}/${id}/thumbnail?v=1` },
      assetOut("0190a000-0000-7000-8000-000000000102", "busy.jpg", "pending"),
    ]);
    const link = await screen.findByRole("link", { name: "beach.jpg" });
    expect(link).toHaveAttribute("href", `/app/studio/assets/${id}`);
    expect(link.querySelector("img")).toHaveAttribute("src", `${ASSETS}/${id}/thumbnail?v=1`);
    expect(screen.getByText("Processing")).toBeInTheDocument();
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
