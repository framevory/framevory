import { createMemoryHistory } from "@tanstack/react-router";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { App } from "../../app/App";
import { assetOut, collectionOut, mockApi, ORGANIZATION, problem, USER } from "../../test/mockApi";
import { expectAccessible } from "../../test/axe";

const ASSETS = `/api/v1/orgs/${ORGANIZATION.id}/assets`;
const UPLOADS = `/api/v1/orgs/${ORGANIZATION.id}/uploads`;
const COLLECTIONS = `/api/v1/orgs/${ORGANIZATION.id}/collections`;
const LAUNCH = collectionOut("0190a000-0000-7000-8000-0000000000c1", "Launch");
const UPLOAD = {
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

/** Render the library of the test organization with a role. */
function renderLibrary(
  role: string,
  assets: ReturnType<typeof assetOut>[],
  handlers: Parameters<typeof mockApi>[0] = {},
  search = "",
) {
  const calls = mockApi({
    "GET /api/v1/me": () => Response.json(USER),
    "GET /api/v1/orgs": () => Response.json([{ ...ORGANIZATION, role }]),
    [`GET ${ASSETS}`]: () => Response.json({ items: assets, next_cursor: null }),
    ...handlers,
  });
  const path = `/app/studio/library${search}`;
  render(<App history={createMemoryHistory({ initialEntries: [path] })} />);
  return calls;
}

/** Return the query of the last request for a path. */
function lastQuery(calls: Request[], path: string): Record<string, string> {
  const urls = calls.map((request) => new URL(request.url)).filter((url) => url.pathname === path);
  return Object.fromEntries(urls.at(-1)?.searchParams ?? []);
}

/** Choose one photo with the upload button. */
async function choosePhoto() {
  const file = new File(["hello"], "beach.jpg", { type: "image/jpeg" });
  fireEvent.change(await screen.findByLabelText("Choose files to upload"), {
    target: { files: [file] },
  });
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
    expect(link.closest("[role=gridcell]")?.querySelector("img")).toHaveAttribute(
      "src",
      `${ASSETS}/${id}/thumbnail?v=1`,
    );
    expect(screen.getByText("Processing")).toBeInTheDocument();
  });

  it("filters and sorts the files and shows their number", async () => {
    const id = "0190a000-0000-7000-8000-000000000101";
    const calls = renderLibrary("viewer", [assetOut(id, "beach.jpg", "ready")], {
      [`GET ${ASSETS}/count`]: () => Response.json({ count: 1234 }),
      [`GET ${COLLECTIONS}`]: () => Response.json([LAUNCH]),
    });
    expect(await screen.findByText("1,234 files")).toBeInTheDocument();
    fireEvent.change(await screen.findByLabelText("Collection"), { target: { value: LAUNCH.id } });
    fireEvent.change(await screen.findByLabelText("Type"), { target: { value: "image" } });
    fireEvent.change(await screen.findByLabelText("Order"), { target: { value: "name" } });
    const query = { collection_id: LAUNCH.id, media: "image", sort: "name" };
    await waitFor(() => {
      expect(lastQuery(calls, ASSETS)).toMatchObject(query);
      expect(lastQuery(calls, `${ASSETS}/count`)).toEqual(query);
    });
    await waitFor(() => {
      expect(screen.getByRole("link", { name: "beach.jpg" })).toHaveAttribute(
        "href",
        `/app/studio/assets/${id}?collection=${LAUNCH.id}&media=image&sort=name`,
      );
    });
    await expectAccessible();
  });

  it("filters by the days when files were taken", async () => {
    const calls = renderLibrary("viewer", []);
    fireEvent.click(await screen.findByRole("button", { name: "Date taken" }));
    await expectAccessible();
    fireEvent.change(screen.getByLabelText("From"), { target: { value: "2026-07-01" } });
    await waitFor(() => {
      expect(lastQuery(calls, ASSETS)).toMatchObject({ captured_from: "2026-07-01" });
    });
    fireEvent.click(await screen.findByRole("button", { name: "Any day" }));
    await waitFor(() => {
      expect(lastQuery(calls, ASSETS)).not.toHaveProperty("captured_from");
    });
    fireEvent.keyDown(screen.getByLabelText("From"), { key: "Escape" });
    expect(screen.queryByLabelText("From")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Date taken" })).toHaveFocus();
  });

  it("explains an empty result and removes all filters", async () => {
    const calls = renderLibrary("viewer", [], {}, "?status=failed&media=audio&sort=name");
    expect(await screen.findByText("No files match the filters")).toBeInTheDocument();
    expect(lastQuery(calls, ASSETS)).toMatchObject({ status: "failed", sort: "name" });
    expect(lastQuery(calls, ASSETS)).not.toHaveProperty("media");
    expect(screen.getByRole("button", { name: "Remove the filter Failed" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Remove all filters" }));
    expect(await screen.findByText("Your library is empty")).toBeInTheDocument();
    expect(lastQuery(calls, ASSETS)).not.toHaveProperty("status");
  });

  it("hides uploads from viewers", async () => {
    renderLibrary("viewer", []);
    expect(await screen.findByText("Your library is empty")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Upload" })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Sources" })).not.toBeInTheDocument();
  });

  it("uploads a chosen file and reloads the assets without a list of uploads", async () => {
    const calls = renderLibrary("editor", [], {
      [`POST ${UPLOADS}`]: () => Response.json(UPLOAD, { status: 201 }),
      [`PUT ${UPLOADS}/${UPLOAD.id}/parts/1`]: () => new Response(null, { status: 204 }),
      [`POST ${UPLOADS}/${UPLOAD.id}/complete`]: () =>
        Response.json({ ...UPLOAD, status: "verifying" }, { status: 202 }),
      [`GET ${UPLOADS}/${UPLOAD.id}`]: () => Response.json({ ...UPLOAD, status: "completed" }),
    });
    const loads = () => calls.filter((request) => new URL(request.url).pathname === ASSETS).length;
    await screen.findByText("Your library is empty");
    expect(loads()).toBe(1);
    await choosePhoto();
    expect(screen.queryByRole("heading", { name: "Current uploads" })).not.toBeInTheDocument();
    await waitFor(() => {
      expect(loads()).toBe(2);
    });
    expect(calls.some((request) => request.method === "PUT")).toBe(true);
    expect(screen.queryByText("beach.jpg")).not.toBeInTheDocument();
  });

  it("counts a failed upload on the sidebar link", async () => {
    renderLibrary("editor", [], {
      [`POST ${UPLOADS}`]: () => Response.json(UPLOAD, { status: 201 }),
      [`PUT ${UPLOADS}/${UPLOAD.id}/parts/1`]: () => problem(422, "checksum_mismatch"),
    });
    await choosePhoto();
    const count = await screen.findByText("1 failed upload");
    expect(count.closest("a")).toHaveAttribute("href", "/app/studio/uploads");
    await expectAccessible();
  });
});
