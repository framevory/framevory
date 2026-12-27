import { createMemoryHistory } from "@tanstack/react-router";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { App } from "../../app/App";
import {
  assetOut,
  collectionOut,
  eventOut,
  mockApi,
  ORGANIZATION,
  POLICIES,
  updateRunOut,
  updatesOut,
  USER,
} from "../../test/mockApi";
import { expectAccessible } from "../../test/axe";

const ORG = `/api/v1/orgs/${ORGANIZATION.id}`;
const HOME = {
  recent: [assetOut("0190a000-0000-7000-8000-000000000101", "beach.jpg", "ready")],
  favorites: [assetOut("0190a000-0000-7000-8000-000000000102", "walk.jpg", "ready")],
  collections: [
    collectionOut("0190a000-0000-7000-8000-0000000000c1", "Launch", {
      cover_urls: ["/cover-1.jpg", "/cover-2.jpg"],
    }),
  ],
  events: [eventOut("0190a000-0000-7000-8000-0000000000e2", "Summer party")],
  suggestion_count: 0,
  failed_count: 0,
  source_problems: [] as unknown[],
};

const DRIVE = "0190a000-0000-7000-8000-000000000302";
const ARCHIVE = "0190a000-0000-7000-8000-000000000301";

/** Render the home page of the test organization for a role. */
function renderHome(role: string, home: Partial<typeof HOME> = {}, instanceAdmin = false) {
  const failure = updateRunOut({ trigger: "automatic", state: "failed", step: "start" });
  const calls = mockApi({
    "GET /api/v1/me": () => Response.json({ ...USER, is_instance_admin: instanceAdmin }),
    "GET /api/v1/admin/updates": () => Response.json(updatesOut({ failure })),
    "GET /api/v1/orgs": () => Response.json([{ ...ORGANIZATION, role }]),
    [`GET ${ORG}/policies`]: () => Response.json(POLICIES),
    [`GET ${ORG}/home`]: () => Response.json({ ...HOME, ...home }),
    [`POST ${ORG}/sources/${DRIVE}/reconnect`]: () =>
      Response.json({ authorize_url: "https://accounts.example.test/again" }),
  });
  render(<App history={createMemoryHistory({ initialEntries: ["/app/studio"] })} />);
  return calls;
}

describe("home", () => {
  it("shows recent work, favorites, collections and events", async () => {
    renderHome("viewer");
    expect(await screen.findByRole("heading", { name: "Recently added" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "beach.jpg" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "walk.jpg" })).toBeInTheDocument();
    const launch = screen.getByRole("link", { name: "Launch" });
    expect(launch.closest("li")?.querySelectorAll("img")).toHaveLength(2);
    expect(screen.getByRole("link", { name: "Summer party" })).toBeInTheDocument();
    expect(screen.getByRole("searchbox")).toBeInTheDocument();
    expect(screen.queryByText("Needs your attention")).not.toBeInTheDocument();
    await expectAccessible();
  });

  it("lists possible events and failed files that need attention", async () => {
    renderHome("editor", { suggestion_count: 2, failed_count: 1 });
    expect(
      await screen.findByRole("heading", { name: "Needs your attention" }),
    ).toBeInTheDocument();
    expect(screen.getByText("Framevory found 2 possible events.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Review" })).toHaveAttribute(
      "href",
      "/app/studio/events?status=suggested",
    );
    expect(screen.getByText("1 file is not in the search.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Show files" })).toHaveAttribute(
      "href",
      "/app/studio/library?status=failed",
    );
    expect(screen.getByRole("button", { name: "Upload" })).toBeInTheDocument();
    await expectAccessible();
  });

  it("starts the new sign-in of a source and shows why another one stopped", async () => {
    const assign = vi.fn();
    vi.stubGlobal("location", { origin: window.location.origin, assign });
    renderHome("admin", {
      source_problems: [
        { id: DRIVE, kind: "google_drive", name: "Press", error_code: "credentials_revoked" },
        { id: ARCHIVE, kind: "local", name: "Archive", error_code: "folder_not_found" },
      ],
    });
    expect(await screen.findByText("Google Drive needs a new sign-in.")).toBeInTheDocument();
    expect(screen.getByText("Archive does not sync.").closest("p")).toHaveTextContent(
      "The folder does not exist or Framevory cannot read it.",
    );
    expect(screen.getByRole("link", { name: "Open sources" })).toHaveAttribute(
      "href",
      "/org-admin/studio/sources",
    );
    await expectAccessible();
    fireEvent.click(screen.getByRole("button", { name: "Connect again: Press" }));
    await waitFor(() => {
      expect(assign).toHaveBeenCalledWith("https://accounts.example.test/again");
    });
  });

  it("tells an instance admin about an automatic update that failed", async () => {
    renderHome("viewer", {}, true);
    const title = await screen.findByText("The automatic update failed.");
    expect(title.closest("p")).toHaveTextContent(
      "Framevory runs 0.1.0-beta.3. Automatic updates are stopped.",
    );
    expect(screen.getByRole("link", { name: "Show details" })).toHaveAttribute(
      "href",
      "/admin/updates",
    );
    await expectAccessible();
  });

  it("does not ask for the updates of the server for other people", async () => {
    const calls = renderHome("admin");
    expect(await screen.findByRole("heading", { name: "Recently added" })).toBeInTheDocument();
    expect(screen.queryByText("The automatic update failed.")).not.toBeInTheDocument();
    expect(calls.some((call) => call.url.endsWith("/admin/updates"))).toBe(false);
  });
});
