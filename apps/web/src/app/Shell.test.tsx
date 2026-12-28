import { createMemoryHistory } from "@tanstack/react-router";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import {
  collectionOut,
  mockApi,
  ORGANIZATION,
  POLICIES,
  updateRunOut,
  updatesOut,
  USER,
} from "../test/mockApi";
import { expectAccessible } from "../test/axe";
import { App } from "./App";

const ORG = `/api/v1/orgs/${ORGANIZATION.id}`;

interface Data {
  user?: typeof USER;
  policies?: typeof POLICIES;
  collections?: ReturnType<typeof collectionOut>[];
  updates?: ReturnType<typeof updatesOut>;
}

/** Render a page of the test organization for a role. */
function renderShell(path: string, role: string, data: Data = {}) {
  mockApi({
    "GET /api/v1/me": () => Response.json(data.user ?? USER),
    "GET /api/v1/orgs": () => Response.json([{ ...ORGANIZATION, role }]),
    [`GET ${ORG}/policies`]: () => Response.json(data.policies ?? POLICIES),
    [`GET ${ORG}/collections`]: () => Response.json(data.collections ?? []),
    "GET /api/v1/admin/updates": () =>
      Response.json(data.updates ?? updatesOut({ available: null })),
  });
  render(<App history={createMemoryHistory({ initialEntries: [path] })} />);
}

afterEach(() => {
  localStorage.clear();
  document.documentElement.classList.remove("dark");
});

describe("app shell", () => {
  it("offers a skip link that moves focus to the page", async () => {
    renderShell("/app/studio/collections", "viewer");
    const skip = await screen.findByRole("link", { name: "Skip to content" });
    fireEvent.click(skip);
    expect(screen.getByRole("main")).toHaveFocus();
    await expectAccessible();
  });

  it("shows links for the role and the policies", async () => {
    renderShell("/app/studio/collections", "viewer");
    const nav = await screen.findByRole("navigation", { name: "Main navigation" });
    expect(await within(nav).findByRole("link", { name: "All collections" })).toHaveAttribute(
      "aria-current",
      "page",
    );
    expect(within(nav).queryByRole("link", { name: "Uploads" })).not.toBeInTheDocument();
    expect(within(nav).queryByRole("link", { name: "People" })).not.toBeInTheDocument();
    expect(within(nav).queryByRole("button", { name: "New collection" })).not.toBeInTheDocument();
  });

  it("shows editor and people links and the first collections", async () => {
    const names = ["Launch", "Brand", "Fair", "Press", "Drafts", "Archive"];
    renderShell("/app/studio/collections", "editor", {
      policies: { ...POLICIES, people_tags_enabled: true },
      collections: names.map((name, index) =>
        collectionOut(`0190a000-0000-7000-8000-0000000000c${String(index)}`, name),
      ),
    });
    const nav = await screen.findByRole("navigation", { name: "Main navigation" });
    expect(await within(nav).findByRole("link", { name: "People" })).toBeInTheDocument();
    expect(within(nav).getByRole("link", { name: "Uploads" })).toBeInTheDocument();
    expect(within(nav).getByRole("link", { name: "Shared links" })).toBeInTheDocument();
    expect(await within(nav).findByRole("link", { name: "Drafts" })).toBeInTheDocument();
    expect(within(nav).queryByRole("link", { name: "Archive" })).not.toBeInTheDocument();
    fireEvent.click(within(nav).getByRole("button", { name: "New collection" }));
    expect(screen.getByRole("dialog", { name: "New collection" })).toBeInTheDocument();
  });

  it("keeps the sidebar and lists the settings by their owner", async () => {
    renderShell("/app/studio/collections", "admin", {
      user: { ...USER, is_instance_admin: true },
    });
    const nav = await screen.findByRole("navigation", { name: "Main navigation" });
    fireEvent.click(await within(nav).findByRole("link", { name: "Settings" }));
    const menu = await screen.findByRole("navigation", { name: "Settings menu" });
    const studio = within(within(menu).getByRole("group", { name: "Studio" }));
    const server = within(within(menu).getByRole("group", { name: "This server" }));
    expect(studio.getByRole("link", { name: "Activity" })).toBeInTheDocument();
    expect(server.getByRole("link", { name: "AI providers" })).toBeInTheDocument();
    expect(server.getByRole("link", { name: "Activity" })).toBeInTheDocument();
    fireEvent.click(studio.getByRole("link", { name: "Policies" }));
    expect(await screen.findByRole("heading", { level: 1, name: "Policies" })).toBeInTheDocument();
    expect(screen.getByRole("navigation", { name: "Main navigation" })).toBe(nav);
    expect(within(nav).getByRole("link", { name: "Settings" })).toHaveAttribute(
      "aria-current",
      "true",
    );
    fireEvent.click(within(menu).getByRole("link", { name: "Appearance" }));
    expect(
      await screen.findByRole("heading", { level: 1, name: "Appearance" }),
    ).toBeInTheDocument();
  });

  it("shows only the member list and personal settings to other roles", async () => {
    renderShell("/settings", "editor");
    const menu = await screen.findByRole("navigation", { name: "Settings menu" });
    await within(menu).findByRole("group", { name: "Studio" });
    const names = within(menu)
      .getAllByRole("link")
      .map((link) => link.textContent);
    expect(names.slice(0, 3)).toEqual(["Members and groups", "Account", "Appearance"]);
    expect(within(menu).queryByRole("group", { name: "This server" })).not.toBeInTheDocument();
  });

  it("offers a new version to an instance admin", async () => {
    const user = { ...USER, is_instance_admin: true };
    renderShell("/app/studio/collections", "viewer", { user, updates: updatesOut() });
    const nav = await screen.findByRole("navigation", { name: "Main navigation" });
    fireEvent.click(await within(nav).findByRole("button", { name: "Upgrade 0.1.0-beta.4" }));
    expect(screen.getByRole("dialog", { name: "Upgrade Framevory" })).toBeInTheDocument();
    await expectAccessible();
  });

  it("links to the page of an update that runs or that needs a command", async () => {
    const user = { ...USER, is_instance_admin: true };
    const active = updateRunOut({ state: "running", step: "images" });
    renderShell("/app/studio/collections", "viewer", { user, updates: updatesOut({ active }) });
    expect(await screen.findByRole("link", { name: "Upgrade in progress" })).toHaveAttribute(
      "href",
      "/upgrade",
    );
    cleanup();
    renderShell("/app/studio/collections", "viewer", {
      user,
      updates: updatesOut({ button: false }),
    });
    expect(await screen.findByRole("link", { name: "Upgrade 0.1.0-beta.4" })).toHaveAttribute(
      "href",
      "/admin/updates",
    );
  });

  it("opens the full menu of a small screen as a dialog that Escape closes", async () => {
    renderShell("/app/studio/collections", "viewer");
    const button = await screen.findByRole("button", { name: "More" });
    button.focus();
    fireEvent.click(button);
    const dialog = screen.getByRole("dialog", { name: "Menu" });
    expect(within(dialog).getByRole("link", { name: "Favorites" })).toBeInTheDocument();
    fireEvent.keyDown(dialog, { key: "Escape" });
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(button).toHaveFocus();
  });

  it("moves to the search field with Ctrl K and searches from any page", async () => {
    renderShell("/app/studio/collections", "viewer");
    const field = await screen.findByRole("searchbox", { name: "Search the library" });
    expect(field).not.toHaveFocus();
    fireEvent.keyDown(document.body, { key: "k", ctrlKey: true });
    expect(field).toHaveFocus();
    fireEvent.change(field, { target: { value: "oak table" } });
    fireEvent.click(screen.getByRole("button", { name: "Search" }));
    expect(await screen.findByRole("heading", { level: 1, name: "Search" })).toBeInTheDocument();
    expect(screen.getByRole("searchbox", { name: "Search the library" })).toHaveValue("oak table");
  });

  it("moves through the account menu with the keyboard", async () => {
    renderShell("/app/studio/collections", "viewer");
    const button = await screen.findByRole("button", { name: /account menu$/ });
    fireEvent.click(button);
    const menu = screen.getByRole("menu");
    const [first, second, last] = within(menu).getAllByRole("menuitem");
    expect(first).toHaveFocus();
    fireEvent.keyDown(menu, { key: "ArrowDown" });
    expect(second).toHaveFocus();
    fireEvent.keyDown(menu, { key: "End" });
    expect(last).toHaveFocus();
    fireEvent.keyDown(menu, { key: "ArrowDown" });
    expect(first).toHaveFocus();
    await expectAccessible();
    fireEvent.keyDown(menu, { key: "Escape" });
    expect(screen.queryByRole("menu")).not.toBeInTheDocument();
    expect(button).toHaveFocus();
    fireEvent.click(button);
    fireEvent.click(screen.getByRole("menuitem", { name: "Account" }));
    expect(await screen.findByRole("heading", { level: 1, name: "Account" })).toBeInTheDocument();
  });

  it("saves the theme on this device", async () => {
    renderShell("/settings", "viewer");
    fireEvent.click(await screen.findByRole("radio", { name: "Dark" }));
    expect(document.documentElement).toHaveClass("dark");
    expect(localStorage.getItem("fv_theme")).toBe("dark");
    fireEvent.click(screen.getByRole("radio", { name: "Light" }));
    expect(document.documentElement).not.toHaveClass("dark");
    fireEvent.click(screen.getByRole("radio", { name: "System" }));
    expect(localStorage.getItem("fv_theme")).toBeNull();
  });
});
