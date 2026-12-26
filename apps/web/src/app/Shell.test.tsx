import { createMemoryHistory } from "@tanstack/react-router";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { mockApi, ORGANIZATION, POLICIES, USER } from "../test/mockApi";
import { expectAccessible } from "../test/axe";
import { App } from "./App";

const ORG = `/api/v1/orgs/${ORGANIZATION.id}`;

/** Render a page of the test organization for a role and policies. */
function renderShell(path: string, role: string, policies = POLICIES) {
  mockApi({
    "GET /api/v1/me": () => Response.json(USER),
    "GET /api/v1/orgs": () => Response.json([{ ...ORGANIZATION, role }]),
    [`GET ${ORG}/policies`]: () => Response.json(policies),
    [`GET ${ORG}/collections`]: () => Response.json([]),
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
    expect(await within(nav).findByRole("link", { name: "Collections" })).toHaveAttribute(
      "aria-current",
      "page",
    );
    expect(within(nav).queryByRole("link", { name: "Uploads" })).not.toBeInTheDocument();
    expect(within(nav).queryByRole("link", { name: "Policies" })).not.toBeInTheDocument();
    expect(within(nav).queryByRole("link", { name: "People" })).not.toBeInTheDocument();
  });

  it("shows admin and people links when they apply", async () => {
    renderShell("/app/studio/collections", "admin", { ...POLICIES, people_tags_enabled: true });
    const nav = await screen.findByRole("navigation", { name: "Main navigation" });
    expect(await within(nav).findByRole("link", { name: "People" })).toBeInTheDocument();
    expect(within(nav).getByRole("link", { name: "Uploads" })).toBeInTheDocument();
    expect(within(nav).getByRole("link", { name: "Shared links" })).toBeInTheDocument();
    expect(within(nav).getByRole("link", { name: "Policies" })).toBeInTheDocument();
    expect(within(nav).getByRole("link", { name: "Jobs" })).toBeInTheDocument();
  });

  it("keeps the sidebar when the page changes", async () => {
    renderShell("/app/studio/collections", "admin");
    const nav = await screen.findByRole("navigation", { name: "Main navigation" });
    fireEvent.click(await within(nav).findByRole("link", { name: "Policies" }));
    expect(await screen.findByRole("heading", { level: 1, name: "Policies" })).toBeInTheDocument();
    expect(screen.getByRole("navigation", { name: "Main navigation" })).toBe(nav);
    fireEvent.click(within(nav).getByRole("link", { name: "Settings" }));
    expect(await screen.findByRole("heading", { level: 1, name: "Settings" })).toBeInTheDocument();
    expect(screen.getByRole("navigation", { name: "Main navigation" })).toBe(nav);
  });

  it("opens the mobile menu as a dialog that Escape closes", async () => {
    renderShell("/app/studio/collections", "viewer");
    const button = await screen.findByRole("button", { name: "Menu" });
    button.focus();
    fireEvent.click(button);
    const dialog = screen.getByRole("dialog", { name: "Framevory" });
    expect(within(dialog).getByRole("link", { name: "Favorites" })).toBeInTheDocument();
    fireEvent.keyDown(dialog, { key: "Escape" });
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(button).toHaveFocus();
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
