import { createMemoryHistory } from "@tanstack/react-router";
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { App } from "../../app/App";
import { mockApi, ORGANIZATION, POLICIES, USER } from "../../test/mockApi";
import { expectAccessible } from "../../test/axe";

const ORG = `/api/v1/orgs/${ORGANIZATION.id}`;

/** Render the policies page for a role. */
function renderPolicies(role: string) {
  return mockApi({
    "GET /api/v1/me": () => Response.json(USER),
    "GET /api/v1/orgs": () => Response.json([{ ...ORGANIZATION, role }]),
    [`GET ${ORG}/policies`]: () => Response.json(POLICIES),
    [`PUT ${ORG}/policies`]: async (request) => Response.json(await request.json()),
  });
}

describe("policies", () => {
  it("lets admins change the organization policies", async () => {
    const calls = renderPolicies("admin");
    render(
      <App history={createMemoryHistory({ initialEntries: ["/org-admin/studio/policies"] })} />,
    );
    const people = await screen.findByRole("checkbox", { name: /Turn on manual people tags/ });
    expect(people).not.toBeChecked();
    fireEvent.click(people);
    fireEvent.click(screen.getByRole("checkbox", { name: /Let viewers download/ }));
    fireEvent.change(screen.getByLabelText("Longest link lifetime in days"), {
      target: { value: "14" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText("The policies are saved.")).toBeInTheDocument();
    const put = calls.find((request) => request.method === "PUT");
    expect(await put?.json()).toEqual({
      ...POLICIES,
      share_max_days: 14,
      viewer_downloads: false,
      people_tags_enabled: true,
    });
    await expectAccessible();
  });

  it("refuses the page to editors", async () => {
    renderPolicies("editor");
    render(
      <App history={createMemoryHistory({ initialEntries: ["/org-admin/studio/policies"] })} />,
    );
    expect(
      await screen.findByText("You do not have permission for this action."),
    ).toBeInTheDocument();
  });
});
