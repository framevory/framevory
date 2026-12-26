import { createMemoryHistory } from "@tanstack/react-router";
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { App } from "../../app/App";
import { mockApi, ORGANIZATION, USER } from "../../test/mockApi";
import { expectAccessible } from "../../test/axe";

const ORG = `/api/v1/orgs/${ORGANIZATION.id}`;
const JOB = {
  id: "0190a000-0000-7000-8000-000000000601",
  kind: "source.sync",
  state: "failed",
  attempt: 5,
  max_attempts: 5,
  error_code: "folder_not_found",
  created_at: "2026-12-08T10:00:00Z",
  updated_at: "2026-12-08T10:00:00Z",
  finished_at: "2026-12-08T10:05:00Z",
};
const EVENT = {
  id: "0190a000-0000-7000-8000-000000000701",
  action: "source.create",
  result: "success",
  target_type: "source",
  target_id: "0190a000-0000-7000-8000-000000000301",
  actor_user_id: USER.id,
  created_at: "2026-12-08T09:00:00Z",
};

/** Render the audit log of the test organization for a role. */
function renderAudit(role: string) {
  let job = JOB;
  const calls = mockApi({
    "GET /api/v1/me": () => Response.json(USER),
    "GET /api/v1/orgs": () => Response.json([{ ...ORGANIZATION, role }]),
    [`GET ${ORG}/audit`]: () => Response.json({ items: [EVENT], next_cursor: null }),
    [`GET ${ORG}/jobs`]: () => Response.json({ items: [job], next_cursor: null }),
    [`POST ${ORG}/jobs/${JOB.id}/retry`]: () => {
      job = { ...JOB, state: "pending" };
      return Response.json(job);
    },
  });
  render(<App history={createMemoryHistory({ initialEntries: ["/org-admin/studio/audit"] })} />);
  return calls;
}

describe("organization audit log", () => {
  it("shows the recent jobs next to the events and retries a failed job", async () => {
    renderAudit("admin");
    expect(await screen.findByText("source.create")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Recent background jobs" })).toBeInTheDocument();
    expect(await screen.findByText("Sync source")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "All jobs" })).toHaveAttribute(
      "href",
      "/org-admin/studio/jobs",
    );
    await expectAccessible();
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText(/^Pending/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Retry" })).not.toBeInTheDocument();
  });

  it("refuses members who are not admins", async () => {
    const calls = renderAudit("editor");
    expect(
      await screen.findByText("You do not have permission for this action."),
    ).toBeInTheDocument();
    expect(calls.some((request) => request.url.includes("/audit"))).toBe(false);
  });
});
