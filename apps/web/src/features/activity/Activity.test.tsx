import { createMemoryHistory } from "@tanstack/react-router";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { App } from "../../app/App";
import { mockApi, ORGANIZATION, USER } from "../../test/mockApi";
import { expectAccessible } from "../../test/axe";

const ORG = `/api/v1/orgs/${ORGANIZATION.id}`;
const RUNNING = "0190a000-0000-7000-8000-000000000601";
const FAILED = "0190a000-0000-7000-8000-000000000602";

/** Return a job as the API lists it. */
function jobOut(id: string, kind: string, state: string, errorCode: string | null = null) {
  return {
    id,
    kind,
    state,
    attempt: 1,
    max_attempts: 5,
    error_code: errorCode,
    created_at: "2026-12-08T10:00:00Z",
    updated_at: "2026-12-08T10:00:00Z",
    finished_at: null,
  };
}

const EVENTS = [
  {
    id: "0190a000-0000-7000-8000-000000000701",
    action: "source.create",
    result: "success",
    target_type: "source",
    target_id: "0190a000-0000-7000-8000-000000000301",
    actor_user_id: USER.id,
    actor_name: "Ada",
    created_at: "2026-12-08T09:00:00Z",
  },
  {
    id: "0190a000-0000-7000-8000-000000000702",
    action: "future.action",
    result: "denied",
    target_type: null,
    target_id: null,
    actor_user_id: "0190a000-0000-7000-8000-0000000000ff",
    actor_name: null,
    created_at: "2026-12-08T08:00:00Z",
  },
];

/** Open an activity page as a member with a role. */
function renderActivity(
  entry: string,
  handlers: Parameters<typeof mockApi>[0],
  { role = "admin", instanceAdmin = false } = {},
) {
  const calls = mockApi({
    "GET /api/v1/me": () => Response.json({ ...USER, is_instance_admin: instanceAdmin }),
    "GET /api/v1/orgs": () => Response.json([{ ...ORGANIZATION, role }]),
    ...handlers,
  });
  render(<App history={createMemoryHistory({ initialEntries: [entry] })} />);
  return calls;
}

describe("activity of an organization", () => {
  it("lets admins retry a failed job and cancel an active one", async () => {
    let running = jobOut(RUNNING, "asset.index", "running");
    let failed = jobOut(FAILED, "asset.transcribe", "failed", "video_too_long");
    renderActivity("/org-admin/studio/activity", {
      [`GET ${ORG}/jobs`]: () => Response.json({ items: [running, failed], next_cursor: null }),
      [`POST ${ORG}/jobs/${RUNNING}/cancel`]: () => {
        running = jobOut(RUNNING, "asset.index", "cancelled", "cancelled");
        return Response.json(running);
      },
      [`POST ${ORG}/jobs/${FAILED}/retry`]: () => {
        failed = jobOut(FAILED, "asset.transcribe", "pending");
        return Response.json(failed);
      },
    });
    const cancel = await screen.findByRole("button", { name: "Cancel the job: Index asset" });
    expect(screen.getByRole("link", { name: "Background jobs" })).toHaveAttribute(
      "aria-current",
      "page",
    );
    const row = within(screen.getByText("Transcribe speech").closest("tr") as HTMLElement);
    expect(row.getByText("The video is longer than the instance limit.")).toBeInTheDocument();
    expect(row.queryByRole("button", { name: /Cancel/ })).not.toBeInTheDocument();
    await expectAccessible();
    fireEvent.click(cancel);
    expect(await screen.findByText("An admin cancelled the job.")).toBeInTheDocument();
    fireEvent.click(row.getByRole("button", { name: "Retry" }));
    expect(await row.findByText("Pending")).toBeInTheDocument();
    expect(row.queryByRole("button", { name: "Retry" })).not.toBeInTheDocument();
  });

  it("shows who did what in the audit log", async () => {
    const calls = renderActivity("/org-admin/studio/activity", {
      [`GET ${ORG}/jobs`]: () => Response.json({ items: [], next_cursor: null }),
      [`GET ${ORG}/audit`]: () => Response.json({ items: EVENTS, next_cursor: null }),
    });
    expect(await screen.findByText("No jobs yet.")).toBeInTheDocument();
    expect(calls.some((request) => request.url.includes("/audit"))).toBe(false);
    fireEvent.click(screen.getByRole("link", { name: "Audit log" }));
    const known = within((await screen.findByText("Added a source")).closest("tr") as HTMLElement);
    expect(known.getByText("Ada")).toBeInTheDocument();
    expect(known.getByText("Success")).toBeInTheDocument();
    const other = within(screen.getByText("future.action").closest("tr") as HTMLElement);
    expect(other.getByText("Not a member now")).toBeInTheDocument();
    expect(other.getByText("0190a000-0000-7000-8000-0000000000ff")).toBeInTheDocument();
    expect(screen.queryByText("No jobs yet.")).not.toBeInTheDocument();
    await expectAccessible();
  });

  it("refuses members who are not admins", async () => {
    const calls = renderActivity("/org-admin/studio/activity?view=audit", {}, { role: "editor" });
    expect(
      await screen.findByText("You do not have permission for this action."),
    ).toBeInTheDocument();
    expect(calls.some((request) => request.url.includes("/audit"))).toBe(false);
  });
});

describe("activity of the server", () => {
  it("shows job counts and failures without content, and the audit log", async () => {
    renderActivity(
      "/admin/activity",
      {
        "GET /api/v1/admin/jobs": () =>
          Response.json({
            counts: [{ kind: "asset.index", state: "pending", count: 12, oldest_due: null }],
            failed: [
              {
                id: FAILED,
                kind: "asset.describe",
                organization_id: null,
                error_code: "ai_not_configured",
                attempt: 3,
                finished_at: "2026-12-08T10:00:00Z",
              },
            ],
          }),
        "GET /api/v1/admin/audit": () => Response.json({ items: EVENTS, next_cursor: null }),
      },
      { instanceAdmin: true },
    );
    expect(await screen.findByText("Index asset")).toBeInTheDocument();
    expect(screen.getByText("12")).toBeInTheDocument();
    expect(screen.getByText("Describe asset")).toBeInTheDocument();
    expect(screen.getByText("3")).toBeInTheDocument();
    await expectAccessible();
    fireEvent.click(screen.getByRole("link", { name: "Audit log" }));
    expect(await screen.findByText("Added a source")).toBeInTheDocument();
  });
});
