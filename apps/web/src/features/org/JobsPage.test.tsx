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

describe("jobs", () => {
  it("lets admins cancel an active job and shows why a job failed", async () => {
    let running = jobOut(RUNNING, "asset.index", "running");
    const calls = mockApi({
      "GET /api/v1/me": () => Response.json(USER),
      "GET /api/v1/orgs": () => Response.json([{ ...ORGANIZATION, role: "admin" }]),
      [`GET ${ORG}/jobs`]: () =>
        Response.json({
          items: [running, jobOut(FAILED, "asset.transcribe", "failed", "video_too_long")],
          next_cursor: null,
        }),
      [`POST ${ORG}/jobs/${RUNNING}/cancel`]: () => {
        running = jobOut(RUNNING, "asset.index", "cancelled", "cancelled");
        return Response.json(running);
      },
    });
    render(<App history={createMemoryHistory({ initialEntries: ["/org-admin/studio/jobs"] })} />);
    const cancel = await screen.findByRole("button", { name: "Cancel the job: Index asset" });
    const failed = screen.getByText("Transcribe speech").closest("tr");
    expect(failed).not.toBeNull();
    if (!failed) return;
    expect(
      within(failed).getByText("The video is longer than the instance limit."),
    ).toBeInTheDocument();
    expect(within(failed).queryByRole("button", { name: /Cancel/ })).not.toBeInTheDocument();
    fireEvent.click(cancel);
    expect(await screen.findByText("An admin cancelled the job.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Cancel the job/ })).not.toBeInTheDocument();
    expect(calls.some((request) => request.url.endsWith("/cancel"))).toBe(true);
    await expectAccessible();
  });
});
