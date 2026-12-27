import { createMemoryHistory } from "@tanstack/react-router";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { App } from "../../app/App";
import { eventOut, mockApi, ORGANIZATION, POLICIES, USER } from "../../test/mockApi";
import { expectAccessible } from "../../test/axe";

const ORG = `/api/v1/orgs/${ORGANIZATION.id}`;
const TRIP = eventOut("0190a000-0000-7000-8000-0000000000e1", "Harbour", {
  status: "suggested",
  origin: "suggested",
});
const PARTY = eventOut("0190a000-0000-7000-8000-0000000000e2", "Summer party");

/** Render the events page for a role; the list answer follows the status filter. */
function renderEvents(path: string, role: string) {
  const calls = mockApi({
    "GET /api/v1/me": () => Response.json(USER),
    "GET /api/v1/orgs": () => Response.json([{ ...ORGANIZATION, role }]),
    [`GET ${ORG}/policies`]: () => Response.json(POLICIES),
    [`GET ${ORG}/events`]: (request) =>
      Response.json(
        new URL(request.url).searchParams.get("status") === "suggested" ? [TRIP] : [PARTY],
      ),
    [`POST ${ORG}/events/suggest`]: () => Response.json({}, { status: 202 }),
    [`POST ${ORG}/events/${TRIP.id}/confirm`]: () =>
      Response.json({ ...TRIP, status: "confirmed" }),
    [`POST ${ORG}/events/${TRIP.id}/dismiss`]: () =>
      Response.json({ ...TRIP, status: "dismissed" }),
  });
  render(<App history={createMemoryHistory({ initialEntries: [path] })} />);
  return calls;
}

describe("events", () => {
  it("shows confirmed events to viewers without review tools", async () => {
    renderEvents("/app/studio/events?status=suggested", "viewer");
    const list = await screen.findByRole("list", { name: "Events" });
    expect(within(list).getByRole("link", { name: "Summer party" })).toBeInTheDocument();
    expect(within(list).getByText(/3 items/)).toBeInTheDocument();
    expect(screen.queryByRole("navigation", { name: "Event lists" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Find events" })).not.toBeInTheDocument();
    await expectAccessible();
  });

  it("lets editors confirm a suggestion with a new name and dismiss one", async () => {
    const calls = renderEvents("/app/studio/events", "editor");
    await screen.findByRole("link", { name: "Summer party" });
    fireEvent.click(screen.getByRole("link", { name: "Suggestions" }));
    expect(await screen.findByRole("link", { name: "Harbour" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Suggestions" })).toHaveAttribute(
      "aria-current",
      "page",
    );
    expect(screen.getByRole("link", { name: "Confirmed" })).not.toHaveAttribute("aria-current");

    fireEvent.click(screen.getByRole("button", { name: "Confirm Harbour" }));
    const dialog = screen.getByRole("dialog", { name: "Confirm the event" });
    fireEvent.change(within(dialog).getByLabelText("Name"), {
      target: { value: "Harbour festival" },
    });
    fireEvent.click(within(dialog).getByRole("button", { name: "Confirm" }));
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });
    const confirm = calls.find((request) => request.url.endsWith("/confirm"));
    expect(await confirm?.json()).toEqual({ name: "Harbour festival" });

    fireEvent.click(screen.getByRole("button", { name: "Dismiss Harbour" }));
    await waitFor(() => {
      expect(calls.some((request) => request.url.endsWith("/dismiss"))).toBe(true);
    });
    fireEvent.click(screen.getByRole("button", { name: "Find events" }));
    expect(
      await screen.findByText(/Framevory looks for events in the background/),
    ).toBeInTheDocument();
  });
});
