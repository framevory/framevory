import { createMemoryHistory } from "@tanstack/react-router";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { App } from "../../app/App";
import { expectAccessible } from "../../test/axe";
import { selectAction } from "../../test/menu";
import {
  assetOut,
  collectionOut,
  mockApi,
  ORGANIZATION,
  POLICIES,
  problem,
  USER,
} from "../../test/mockApi";
import { idsBetween } from "./selection";

const ORG = `/api/v1/orgs/${ORGANIZATION.id}`;
const NAMES = ["beach.jpg", "walk.jpg", "car.jpg", "harbor.jpg"];
const FILES = NAMES.map((name, index) =>
  assetOut(`0190a000-0000-7000-8000-00000000010${String(index)}`, name, "ready"),
);
const IDS = FILES.map((file) => file.id);
const LAUNCH = collectionOut("0190a000-0000-7000-8000-0000000000c1", "Launch");

/** Render a page with four files for a role. */
function renderFiles(
  role: string,
  handlers: Parameters<typeof mockApi>[0] = {},
  path = "/app/studio/library",
) {
  const files = () => Response.json({ items: FILES, next_cursor: null });
  const calls = mockApi({
    "GET /api/v1/me": () => Response.json(USER),
    "GET /api/v1/orgs": () => Response.json([{ ...ORGANIZATION, role }]),
    [`GET ${ORG}/assets`]: files,
    [`GET ${ORG}/favorites`]: files,
    [`GET ${ORG}/policies`]: () => Response.json(POLICIES),
    [`GET ${ORG}/collections`]: () => Response.json([LAUNCH]),
    ...handlers,
  });
  render(<App history={createMemoryHistory({ initialEntries: [path] })} />);
  return calls;
}

/** Return the checkbox of a file. */
function box(name: string) {
  return screen.getByRole("checkbox", { name: `Select ${name}` });
}

/** Return the names of the selected files. */
function selected() {
  return NAMES.filter((name) => (box(name) as HTMLInputElement).checked);
}

/** Return the body of the last POST request. */
async function lastBody(calls: Request[]): Promise<unknown> {
  return calls
    .filter((request) => request.method === "POST")
    .at(-1)
    ?.json();
}

const done = () => new Response(null, { status: 204 });

describe("selection", () => {
  it("finds the files between two files in both directions", () => {
    expect(idsBetween(["a", "b", "c", "d"], "d", "b")).toEqual(["b", "c", "d"]);
    expect(idsBetween(["a", "b"], "gone", "b")).toEqual(["b"]);
  });

  it("selects with the checkbox, a range, a click and the keyboard", async () => {
    renderFiles("viewer");
    fireEvent.click(await screen.findByRole("checkbox", { name: "Select walk.jpg" }));
    const bar = screen.getByRole("region", { name: "Selected files" });
    expect(within(bar).getByText("1 selected")).toBeInTheDocument();
    expect(box("walk.jpg").closest("[role=gridcell]")).toHaveAttribute("aria-selected", "true");
    fireEvent.click(box("harbor.jpg"), { shiftKey: true });
    expect(selected()).toEqual(["walk.jpg", "car.jpg", "harbor.jpg"]);
    fireEvent.click(screen.getByRole("link", { name: "car.jpg" }), { detail: 1 });
    expect(selected()).toEqual(["walk.jpg", "harbor.jpg"]);
    fireEvent.keyDown(screen.getByRole("link", { name: "beach.jpg" }), { key: " " });
    expect(within(bar).getByText("3 selected")).toBeInTheDocument();
    await expectAccessible();
    fireEvent.keyDown(document.body, { key: "Escape" });
    expect(selected()).toEqual([]);
    expect(screen.queryByRole("region", { name: "Selected files" })).not.toBeInTheDocument();
  });

  it("offers viewers only favorites and downloads", async () => {
    const calls = renderFiles("viewer", { [`POST ${ORG}/favorites`]: done });
    fireEvent.click(await screen.findByRole("checkbox", { name: "Select beach.jpg" }));
    const download = await screen.findByRole("link", { name: "Download" });
    expect(download).toHaveAttribute("href", `${ORG}/assets/${String(IDS[0])}/download`);
    fireEvent.click(box("car.jpg"));
    expect(download).toHaveAttribute(
      "href",
      `${ORG}/assets/archive?ids=${String(IDS[0])},${String(IDS[2])}`,
    );
    expect(screen.queryByRole("button", { name: "Add to collection" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Share" })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Favorite" }));
    expect(await screen.findByText("2 files are now favorites")).toBeInTheDocument();
    expect(await lastBody(calls)).toEqual({ asset_ids: [IDS[0], IDS[2]] });
    expect(selected()).toEqual([]);
  });

  it("adds files to a collection and keeps the selection when this fails", async () => {
    let failing = true;
    const calls = renderFiles("editor", {
      [`POST ${ORG}/collections/${LAUNCH.id}/assets`]: () =>
        failing ? problem(404, "not_found") : done(),
    });
    fireEvent.click(await screen.findByRole("checkbox", { name: "Select beach.jpg" }));
    await screen.findByRole("link", { name: "Launch" });
    await selectAction("Add to collection", "Launch");
    expect(await screen.findByRole("alert")).toBeInTheDocument();
    expect(selected()).toEqual(["beach.jpg"]);
    failing = false;
    await selectAction("Add to collection", "Launch");
    expect(await screen.findByText("1 file is now in Launch")).toBeInTheDocument();
    expect(await lastBody(calls)).toEqual({ asset_ids: [IDS[0]] });
  });

  it("shares many files as a new collection", async () => {
    const calls = renderFiles("editor", {
      [`POST ${ORG}/collections`]: () =>
        Response.json({ ...LAUNCH, name: "For Ana", asset_count: 2 }, { status: 201 }),
    });
    fireEvent.click(await screen.findByRole("checkbox", { name: "Select beach.jpg" }));
    fireEvent.click(box("walk.jpg"));
    fireEvent.click(await screen.findByRole("button", { name: "Share" }));
    const dialog = await screen.findByRole("dialog", { name: "Share 2 files" });
    await expectAccessible();
    fireEvent.change(within(dialog).getByLabelText("Name"), { target: { value: "For Ana" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Create collection" }));
    expect(await screen.findByRole("dialog", { name: /For Ana/ })).toBeInTheDocument();
    expect(await lastBody(calls)).toMatchObject({ name: "For Ana", asset_ids: [IDS[0], IDS[1]] });
  });

  it("removes files from the favorites", async () => {
    const calls = renderFiles(
      "viewer",
      { [`POST ${ORG}/favorites/remove`]: done },
      "/app/studio/favorites",
    );
    fireEvent.click(await screen.findByRole("checkbox", { name: "Select car.jpg" }));
    expect(screen.queryByRole("button", { name: "Favorite" })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Remove from favorites" }));
    expect(await screen.findByText("Removed 1 file")).toBeInTheDocument();
    expect(await lastBody(calls)).toEqual({ asset_ids: [IDS[2]] });
    fireEvent.click(screen.getByRole("button", { name: "Close" }));
    await waitFor(() => {
      expect(screen.queryByText("Removed 1 file")).not.toBeInTheDocument();
    });
  });
});
