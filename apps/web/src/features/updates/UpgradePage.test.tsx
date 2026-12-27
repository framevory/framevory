import { createMemoryHistory } from "@tanstack/react-router";
import { render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { App } from "../../app/App";
import { expectAccessible } from "../../test/axe";
import { mockApi, problem, updateRunOut, updatesOut } from "../../test/mockApi";

const RUNNING = updateRunOut({ state: "running", step: "backup", finished_at: null });

/** Render the page that follows an update. */
function renderUpgrade(handlers: Parameters<typeof mockApi>[0]) {
  mockApi(handlers);
  render(<App history={createMemoryHistory({ initialEntries: ["/upgrade"] })} />);
}

/** Replace the address bar and return its function that opens a page. */
function stubLocation() {
  const assign = vi.fn();
  vi.stubGlobal("location", { origin: window.location.origin, assign });
  return assign;
}

describe("upgrade page", () => {
  it("shows the step that runs", async () => {
    renderUpgrade({
      "GET /api/v1/admin/updates": () =>
        Response.json(updatesOut({ active: RUNNING, history: [RUNNING] })),
    });
    expect(
      await screen.findByRole("heading", { name: "Upgrade to 0.1.0-beta.4" }),
    ).toBeInTheDocument();
    const [verify, images, backup, start] = screen.getAllByRole("listitem");
    expect(verify).toHaveTextContent("The signature is correct (done)");
    expect(images).toHaveTextContent("The new version is downloaded (done)");
    expect(backup).toHaveAttribute("aria-current", "step");
    expect(start).not.toHaveAttribute("aria-current");
    await expectAccessible();
  });

  it("reads the progress from the web server while Framevory is stopped", async () => {
    let stopped = false;
    renderUpgrade({
      "GET /api/v1/admin/updates": () => {
        if (stopped) return new Response("", { status: 502 });
        stopped = true;
        return Response.json(updatesOut({ active: RUNNING, history: [RUNNING] }));
      },
      "GET /update-progress.json": () => Response.json({ state: "running", step: "start" }),
    });
    expect(
      await screen.findByText("This takes approximately one minute.", {}, { timeout: 6000 }),
    ).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Upgrade to 0.1.0-beta.4" })).toBeInTheDocument();
  }, 10_000);

  it("opens the new version when it answers", async () => {
    const assign = stubLocation();
    renderUpgrade({
      "GET /api/v1/admin/updates": () =>
        Response.json(updatesOut({ available: null, history: [updateRunOut()] })),
    });
    await waitFor(() => {
      expect(assign).toHaveBeenCalledWith("/");
    });
  });

  it("waits for the new version when only the web server answers", async () => {
    const assign = stubLocation();
    renderUpgrade({
      "GET /api/v1/admin/updates": () => new Response("", { status: 502 }),
      "GET /update-progress.json": () => Response.json({ state: "succeeded", step: "done" }),
    });
    expect(await screen.findByText("Framevory opens", { selector: "li *" })).toBeInTheDocument();
    await new Promise((resolve) => setTimeout(resolve, 1500));
    expect(assign).not.toHaveBeenCalled();
  });

  it("says when the old version comes back", async () => {
    const run = updateRunOut({ state: "running", step: "return", finished_at: null });
    renderUpgrade({
      "GET /api/v1/admin/updates": () => Response.json(updatesOut({ active: run, history: [run] })),
    });
    expect(
      await screen.findByText(
        "The new version did not start. The old version comes back with your data.",
      ),
    ).toBeInTheDocument();
  });

  it("shows why an update failed", async () => {
    const run = updateRunOut({ state: "failed", step: "images" });
    renderUpgrade({
      "GET /api/v1/admin/updates": () => Response.json(updatesOut({ history: [run] })),
    });
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("The server could not download the new version.");
    expect(alert).toHaveTextContent("Framevory still runs 0.1.0-beta.3.");
    expect(screen.getByRole("link", { name: "Open the update settings" })).toHaveAttribute(
      "href",
      "/admin/updates",
    );
    await expectAccessible();
  });

  it("offers the way back when no upgrade is in progress", async () => {
    renderUpgrade({ "GET /api/v1/admin/updates": () => problem(401, "not_authenticated") });
    expect(await screen.findByText("No upgrade is in progress.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open Framevory" })).toBeInTheDocument();
  });
});
