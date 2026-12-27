import { createMemoryHistory } from "@tanstack/react-router";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { App } from "../../app/App";
import { assetOut, collectionOut, mockApi, ORGANIZATION, POLICIES, USER } from "../../test/mockApi";
import { expectAccessible } from "../../test/axe";
import { selectAction } from "../../test/menu";

const ORG = `/api/v1/orgs/${ORGANIZATION.id}`;
const ID = "0190a000-0000-7000-8000-0000000000c1";
const GROUP = { id: "0190a000-0000-7000-8000-0000000000b1", name: "Marketing", member_count: 2 };
const BEACH = assetOut("0190a000-0000-7000-8000-000000000101", "beach.jpg", "ready");

/** Render a collections page for a role with API handlers. */
function renderAt(path: string, role: string, handlers: Parameters<typeof mockApi>[0] = {}) {
  const calls = mockApi({
    "GET /api/v1/me": () => Response.json(USER),
    "GET /api/v1/orgs": () => Response.json([{ ...ORGANIZATION, role }]),
    [`GET ${ORG}/policies`]: () => Response.json(POLICIES),
    ...handlers,
  });
  render(<App history={createMemoryHistory({ initialEntries: [path] })} />);
  return calls;
}

describe("collections", () => {
  it("lists collections and lets editors create one", async () => {
    const created = collectionOut(ID, "Launch");
    const calls = renderAt("/app/studio/collections", "editor", {
      [`GET ${ORG}/collections`]: () =>
        Response.json([
          collectionOut("0190a000-0000-7000-8000-0000000000c2", "Brand", {
            asset_count: 2,
            restricted: true,
          }),
        ]),
      [`POST ${ORG}/collections`]: () => Response.json(created, { status: 201 }),
      [`GET ${ORG}/collections/${ID}`]: () => Response.json(created),
      [`GET ${ORG}/collections/${ID}/assets`]: () =>
        Response.json({ items: [], next_cursor: null }),
    });
    const list = await screen.findByRole("list", { name: "Collections" });
    expect(within(list).getByRole("link", { name: "Brand" })).toBeInTheDocument();
    expect(within(list).getByText("2 items")).toBeInTheDocument();
    expect(within(list).getByText("Restricted")).toBeInTheDocument();

    const page = within(screen.getByRole("main"));
    fireEvent.click(page.getByRole("button", { name: "New collection" }));
    const dialog = screen.getByRole("dialog", { name: "New collection" });
    fireEvent.click(within(dialog).getByRole("button", { name: "Create collection" }));
    expect(await within(dialog).findByText("Enter 1 to 200 characters.")).toBeInTheDocument();
    fireEvent.change(within(dialog).getByLabelText("Name"), { target: { value: " Launch " } });
    fireEvent.change(within(dialog).getByLabelText("Description"), { target: { value: "Spring" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Create collection" }));
    expect(await screen.findByRole("heading", { name: "Launch" })).toBeInTheDocument();
    expect(await screen.findByText("This collection is empty")).toBeInTheDocument();
    const post = calls.find((request) => request.method === "POST");
    expect(await post?.json()).toEqual({ name: "Launch", description: "Spring" });
    await expectAccessible();
  });

  it("shows viewers the collections without changes", async () => {
    renderAt("/app/studio/collections", "viewer", {
      [`GET ${ORG}/collections`]: () => Response.json([]),
    });
    expect(await screen.findByText("No collections yet")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "New collection" })).not.toBeInTheDocument();
  });

  it("lets admins restrict a collection to groups and editors remove items", async () => {
    vi.stubGlobal("confirm", () => true);
    const calls = renderAt(`/app/studio/collections/${ID}`, "admin", {
      [`GET ${ORG}/collections/${ID}`]: () =>
        Response.json(collectionOut(ID, "Launch", { asset_count: 1 })),
      [`GET ${ORG}/collections/${ID}/assets`]: () =>
        Response.json({ items: [BEACH], next_cursor: null }),
      [`GET ${ORG}/collections/${ID}/access`]: () =>
        Response.json({ restricted: false, group_ids: [] }),
      [`PUT ${ORG}/collections/${ID}/access`]: () =>
        Response.json({ restricted: true, group_ids: [GROUP.id] }),
      [`GET ${ORG}/groups`]: () => Response.json([GROUP]),
      [`DELETE ${ORG}/collections/${ID}/assets/${BEACH.id}`]: () =>
        new Response(null, { status: 204 }),
    });
    expect(await screen.findByRole("grid", { name: "Launch" })).toBeInTheDocument();
    await selectAction("More actions", "Access");
    const dialog = await screen.findByRole("dialog", { name: "Access to Launch" });
    fireEvent.click(
      await within(dialog).findByRole("checkbox", { name: /Restrict this collection/ }),
    );
    fireEvent.click(within(dialog).getByRole("checkbox", { name: "Marketing" }));
    fireEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });
    const put = calls.find((request) => request.method === "PUT");
    expect(await put?.json()).toEqual({ restricted: true, group_ids: [GROUP.id] });

    fireEvent.click(screen.getByRole("button", { name: "Remove beach.jpg from the collection" }));
    await waitFor(() => {
      expect(calls.some((request) => request.method === "DELETE")).toBe(true);
    });
  });
});
