import { createMemoryHistory } from "@tanstack/react-router";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { App } from "../../app/App";
import { mockApi, ORGANIZATION, POLICIES, problem, USER } from "../../test/mockApi";
import { expectAccessible } from "../../test/axe";

const ORG = `/api/v1/orgs/${ORGANIZATION.id}`;
const PERSON = {
  id: "0190a000-0000-7000-8000-0000000000d1",
  name: "Grace",
  directory_ref: "E-7",
  asset_count: 4,
};

/** Render the people page for a role and a people tag policy. */
function renderPeople(
  role: string,
  enabled: boolean,
  handlers: Parameters<typeof mockApi>[0] = {},
) {
  const calls = mockApi({
    "GET /api/v1/me": () => Response.json(USER),
    "GET /api/v1/orgs": () => Response.json([{ ...ORGANIZATION, role }]),
    [`GET ${ORG}/policies`]: () => Response.json({ ...POLICIES, people_tags_enabled: enabled }),
    [`GET ${ORG}/people`]: () => Response.json([PERSON]),
    ...handlers,
  });
  render(<App history={createMemoryHistory({ initialEntries: ["/app/studio/people"] })} />);
  return calls;
}

describe("people", () => {
  it("explains that people tags are off", async () => {
    const calls = renderPeople("admin", false);
    expect(await screen.findByText("People tags are off")).toBeInTheDocument();
    expect(screen.getByText("Turn on manual people tags in Policies.")).toBeInTheDocument();
    expect(calls.some((request) => request.url.endsWith("/people"))).toBe(false);
    await expectAccessible();
  });

  it("lists people as manual tags and lets admins add one", async () => {
    const calls = renderPeople("admin", true, {
      [`POST ${ORG}/people`]: () => problem(409, "directory_ref_taken"),
    });
    expect(await screen.findByRole("link", { name: "Grace" })).toBeInTheDocument();
    expect(screen.getByText(/Framevory does not detect or recognize faces/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Add person" }));
    const dialog = screen.getByRole("dialog", { name: "Add person" });
    fireEvent.change(within(dialog).getByLabelText("Name"), { target: { value: "Ada" } });
    fireEvent.change(within(dialog).getByLabelText("Directory reference"), {
      target: { value: "E-7" },
    });
    fireEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    expect(
      await within(dialog).findByText("Another person has this directory reference."),
    ).toBeInTheDocument();
    await waitFor(() => {
      expect(calls.some((request) => request.method === "POST")).toBe(true);
    });
  });

  it("hides changes from editors", async () => {
    renderPeople("editor", true);
    expect(await screen.findByRole("link", { name: "Grace" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Add person" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Edit Grace" })).not.toBeInTheDocument();
  });
});
