import { createMemoryHistory } from "@tanstack/react-router";
import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { App } from "../../app/App";
import { expectAccessible } from "../../test/axe";
import { mockApi, ORGANIZATION, POLICIES, USER } from "../../test/mockApi";

const ORG = `/api/v1/orgs/${ORGANIZATION.id}`;
const SUSPENDED = { ...ORGANIZATION, suspended: true };

/** Render a page as an instance admin who is a member of a suspended organization. */
function renderPage(path: string) {
  mockApi({
    "GET /api/v1/me": () => Response.json({ ...USER, is_instance_admin: true }),
    "GET /api/v1/orgs": () => Response.json([SUSPENDED]),
    "GET /api/v1/admin/organizations": () =>
      Response.json([
        { ...ORGANIZATION, suspended_at: "2026-12-09T10:00:00Z" },
        {
          ...ORGANIZATION,
          id: "0190a000-0000-7000-8000-000000000003",
          name: "Other",
          slug: "other",
          suspended_at: null,
        },
        {
          ...ORGANIZATION,
          id: "0190a000-0000-7000-8000-000000000004",
          name: "Gone",
          slug: "gone",
          suspended_at: "2026-12-09T10:00:00Z",
          deleted_at: "2026-12-10T10:00:00Z",
        },
      ]),
    [`GET ${ORG}/policies`]: () => Response.json(POLICIES),
    [`GET ${ORG}/collections`]: () => Response.json([]),
  });
  render(<App history={createMemoryHistory({ initialEntries: [path] })} />);
}

describe("Suspension", () => {
  it("tells members that a suspended organization is read-only", async () => {
    renderPage("/app/studio/collections");
    expect(await screen.findByText(/^Studio is suspended\./)).toBeInTheDocument();
    await expectAccessible();
  });

  it("shows no notice on pages outside the organization", async () => {
    renderPage("/settings");
    expect(await screen.findByRole("radio", { name: "Dark" })).toBeInTheDocument();
    expect(screen.queryByText(/is suspended\./)).not.toBeInTheDocument();
  });

  it("marks suspended organizations in the instance list", async () => {
    renderPage("/admin/organizations");
    const studio = (await screen.findByText("studio")).closest("li");
    const other = screen.getByText("other").closest("li");
    expect(studio && within(studio).getByText("Suspended")).toBeInTheDocument();
    expect(other && within(other).queryByText("Suspended")).toBeNull();
    const gone = screen.getByText("gone").closest("li");
    expect(gone && within(gone).getByText("Being deleted")).toBeInTheDocument();
    expect(gone && within(gone).queryByText("Suspended")).toBeNull();
    await expectAccessible();
  });
});
