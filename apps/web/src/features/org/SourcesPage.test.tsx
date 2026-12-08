import { createMemoryHistory } from "@tanstack/react-router";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { App } from "../../app/App";
import { mockApi, ORGANIZATION, problem, USER } from "../../test/mockApi";

const ORG = `/api/v1/orgs/${ORGANIZATION.id}`;
const GROUP = { id: "0190a000-0000-7000-8000-000000000201", name: "Photographers" };
const LOCAL = {
  id: "0190a000-0000-7000-8000-000000000301",
  kind: "local",
  name: "Archive",
  settings: { root_id: "media", subpath: "2026" },
  access: "organization",
  group_ids: [],
  status: "error",
  last_error_code: "folder_not_found",
  last_sync_at: null,
  created_at: "2026-12-08T10:00:00Z",
};

/** Render the sources page of the test organization. */
function renderSources(handlers: Parameters<typeof mockApi>[0] = {}, role = "admin") {
  const calls = mockApi({
    "GET /api/v1/me": () => Response.json(USER),
    "GET /api/v1/orgs": () => Response.json([{ ...ORGANIZATION, role }]),
    [`GET ${ORG}/sources`]: () => Response.json([LOCAL]),
    [`GET ${ORG}/local-roots`]: () => Response.json([{ id: "media", display_name: "Media" }]),
    [`GET ${ORG}/groups`]: () => Response.json([GROUP]),
    [`GET ${ORG}/jobs`]: () => Response.json({ items: [], next_cursor: null }),
    ...handlers,
  });
  render(<App history={createMemoryHistory({ initialEntries: ["/org-admin/studio/sources"] })} />);
  return calls;
}

describe("sources", () => {
  it("shows the state and the last error of each source", async () => {
    renderSources();
    expect(await screen.findByText("Archive")).toBeInTheDocument();
    expect(screen.getByText(/Server folder · Error/)).toBeInTheDocument();
    expect(screen.getByText("This folder does not exist on the server.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Sources" })).toBeInTheDocument();
  });

  it("adds a restricted server folder for selected groups", async () => {
    const calls = renderSources({
      [`POST ${ORG}/sources`]: () => Response.json(LOCAL, { status: 201 }),
    });
    const form = await findForm("Add a server folder");
    fireEvent.input(form.getByLabelText("Name"), { target: { value: "Events" } });
    fireEvent.change(form.getByLabelText("Media folder"), { target: { value: "media" } });
    fireEvent.input(form.getByLabelText("Subfolder"), { target: { value: "2026/events" } });
    fireEvent.change(form.getByLabelText("Access"), { target: { value: "restricted" } });
    fireEvent.click(await form.findByLabelText("Photographers"));
    fireEvent.click(form.getByRole("button", { name: "Add source" }));
    await waitFor(() => {
      expect(calls.some((request) => request.method === "POST")).toBe(true);
    });
    const create = calls.find((request) => request.method === "POST");
    expect(await create?.json()).toEqual({
      kind: "local",
      name: "Events",
      root_id: "media",
      subpath: "2026/events",
      access: "restricted",
      group_ids: [GROUP.id],
    });
  });

  it("explains a refused bucket address", async () => {
    renderSources({ [`POST ${ORG}/sources`]: () => problem(422, "endpoint_not_allowed") });
    const form = await findForm("Add an S3 bucket");
    fireEvent.input(form.getByLabelText("Name"), { target: { value: "Bucket" } });
    fireEvent.input(form.getByLabelText("Endpoint"), {
      target: { value: "http://169.254.169.254" },
    });
    fireEvent.input(form.getByLabelText("Bucket"), { target: { value: "photos" } });
    fireEvent.input(form.getByLabelText("Access key"), { target: { value: "key" } });
    fireEvent.input(form.getByLabelText("Secret key"), { target: { value: "secret" } });
    fireEvent.click(form.getByRole("button", { name: "Add source" }));
    expect(
      await screen.findByText("Framevory does not connect to this address."),
    ).toBeInTheDocument();
  });

  it("refuses members who are not admins", async () => {
    renderSources({}, "editor");
    expect(
      await screen.findByText("You do not have permission for this action."),
    ).toBeInTheDocument();
  });
});

/** Return queries scoped to the card with the given heading. */
async function findForm(title: string) {
  const heading = await screen.findByRole("heading", { name: title });
  return within(heading.closest("section") as HTMLElement);
}
