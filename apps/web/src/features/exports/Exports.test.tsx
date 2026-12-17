import { createMemoryHistory } from "@tanstack/react-router";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { App } from "../../app/App";
import type { Schemas } from "../../lib/api/client";
import { expectAccessible } from "../../test/axe";
import { mockApi, ORGANIZATION, USER } from "../../test/mockApi";

const EXPORTS = `/api/v1/orgs/${ORGANIZATION.id}/exports`;

/** Return an export as the API lists it. */
function exportOut(id: string, change: Partial<Schemas["ExportOut"]> = {}): Schemas["ExportOut"] {
  return {
    id,
    status: "ready",
    size: 3 * 1024 * 1024,
    asset_count: 12,
    file_count: 10,
    error_code: null,
    created_at: "2026-12-10T09:00:00Z",
    finished_at: "2026-12-10T09:05:00Z",
    expires_at: "2026-12-17T09:05:00Z",
    ...change,
  };
}

/** Render the export page for a member with a role. */
function renderPage(role: string, handlers: Parameters<typeof mockApi>[0] = {}) {
  const calls = mockApi({
    "GET /api/v1/me": () => Response.json(USER),
    "GET /api/v1/orgs": () => Response.json([{ ...ORGANIZATION, role }]),
    ...handlers,
  });
  render(<App history={createMemoryHistory({ initialEntries: ["/org-admin/studio/export"] })} />);
  return calls;
}

describe("Exports", () => {
  it("lists the exports with a download link for a ready one", async () => {
    renderPage("admin", {
      [`GET ${EXPORTS}`]: () =>
        Response.json([
          exportOut("0190a000-0000-7000-8000-0000000000e1"),
          exportOut("0190a000-0000-7000-8000-0000000000e2", {
            status: "failed",
            error_code: "export_failed",
          }),
        ]),
    });
    const link = await screen.findByRole("link", { name: /^Download the export of/ });
    expect(link).toHaveAttribute(
      "href",
      `${EXPORTS}/0190a000-0000-7000-8000-0000000000e1/download`,
    );
    expect(screen.getByText(/^10 files and 12 listed items, 3 MB\./)).toBeInTheDocument();
    expect(screen.getByText("Failed: The export failed. Start a new one.")).toBeInTheDocument();
    await expectAccessible();
  });

  it("starts an export and waits while it runs", async () => {
    let started = false;
    const calls = renderPage("admin", {
      [`GET ${EXPORTS}`]: () =>
        Response.json(
          started ? [exportOut("0190a000-0000-7000-8000-0000000000e3", { status: "pending" })] : [],
        ),
      [`POST ${EXPORTS}`]: () => {
        started = true;
        return Response.json(
          exportOut("0190a000-0000-7000-8000-0000000000e3", { status: "pending" }),
          {
            status: 202,
          },
        );
      },
    });
    expect(await screen.findByText("There are no exports.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Start an export" }));
    expect(await screen.findByText("Waiting to start.")).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Start an export" })).toBeDisabled();
    });
    expect(calls.some((call) => call.method === "POST" && call.url.endsWith("/exports"))).toBe(
      true,
    );
  });

  it("refuses members who are not admins", async () => {
    renderPage("editor");
    expect(
      await screen.findByText("You do not have permission for this action."),
    ).toBeInTheDocument();
  });
});
