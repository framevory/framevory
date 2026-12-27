import { createMemoryHistory } from "@tanstack/react-router";
import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { App } from "../../app/App";
import { mockApi, USER } from "../../test/mockApi";
import { expectAccessible } from "../../test/axe";

/** Render an instance admin page. */
function renderAdmin(path: string, handlers: Parameters<typeof mockApi>[0], admin = true) {
  mockApi({
    "GET /api/v1/me": () => Response.json({ ...USER, is_instance_admin: admin }),
    "GET /api/v1/orgs": () => Response.json([]),
    ...handlers,
  });
  render(<App history={createMemoryHistory({ initialEntries: [path] })} />);
}

describe("instance status", () => {
  it("shows the health of each dependency", async () => {
    renderAdmin("/admin/health", {
      "GET /api/v1/admin/health": () =>
        Response.json({
          version: "0.1.0",
          checks: [
            { name: "database", status: "ok", latency_ms: 2, error_code: null },
            { name: "redis", status: "ok", latency_ms: 1, error_code: null },
            { name: "storage", status: "failed", latency_ms: 30, error_code: "unavailable" },
          ],
          ai: [
            {
              task: "vision",
              status: "ready",
              provider: "openai",
              model: "vision-model",
              has_fallback: true,
            },
            {
              task: "transcription",
              status: "not_configured",
              provider: null,
              model: null,
              has_fallback: false,
            },
          ],
        }),
    });
    expect(await screen.findByText("Framevory version 0.1.0")).toBeInTheDocument();
    expect(screen.getByText("Managed storage")).toBeInTheDocument();
    expect(screen.getByText("Not working")).toBeInTheDocument();
    expect(screen.getByText(/Framevory cannot reach this service/)).toBeInTheDocument();
    expect(screen.getByText("Image descriptions")).toBeInTheDocument();
    expect(screen.getByText("OpenAI · vision-model · with fallback")).toBeInTheDocument();
    expect(screen.getByText("Ready")).toBeInTheDocument();
    expect(screen.getByText("No provider")).toBeInTheDocument();
    await expectAccessible();
  });

  it("refuses the pages to other users", async () => {
    renderAdmin("/admin/health", {}, false);
    expect(
      await screen.findByText("You do not have permission for this action."),
    ).toBeInTheDocument();
  });
});
