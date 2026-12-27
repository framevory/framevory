import { createMemoryHistory } from "@tanstack/react-router";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { App } from "../../app/App";
import type { Schemas } from "../../lib/api/client";
import { expectAccessible } from "../../test/axe";
import { mockApi, problem, updateRunOut, updatesOut, USER } from "../../test/mockApi";

const START = "POST /api/v1/admin/updates/start";
const SETTINGS = "PUT /api/v1/admin/updates/settings";
const FAILED = updateRunOut({
  trigger: "automatic",
  state: "failed",
  step: "start",
  started_by: null,
});

/** Render the update page of an instance admin; stored settings come back from the server. */
function renderUpdates(
  change: Partial<Schemas["UpdatesOut"]> = {},
  handlers: Parameters<typeof mockApi>[0] = {},
) {
  let updates = updatesOut(change);
  const calls = mockApi({
    "GET /api/v1/me": () => Response.json({ ...USER, is_instance_admin: true }),
    "GET /api/v1/orgs": () => Response.json([]),
    "GET /api/v1/admin/updates": () => Response.json(updates),
    [SETTINGS]: async (request) => {
      updates = { ...updates, ...((await request.json()) as Schemas["UpdateSettingsIn"]) };
      return Response.json(updates);
    },
    ...handlers,
  });
  render(<App history={createMemoryHistory({ initialEntries: ["/admin/updates"] })} />);
  return calls;
}

/** Return the bodies of the calls to one address. */
async function bodies(calls: Request[], call: string): Promise<unknown[]> {
  const [method, path] = call.split(" ");
  return Promise.all(
    calls
      .filter((item) => item.method === method && new URL(item.url).pathname === path)
      .map((item) => item.clone().json() as Promise<unknown>),
  );
}

/** Open the dialog from the page. */
async function openDialog() {
  const page = await screen.findByRole("main");
  fireEvent.click(await within(page).findByRole("button", { name: "Upgrade" }));
  return within(screen.getByRole("dialog", { name: "Upgrade Framevory" }));
}

describe("updates page", () => {
  it("shows the new version, the settings and the last updates", async () => {
    renderUpdates({ history: [updateRunOut({ to_version: "0.1.0-beta.3" })] });
    expect(await screen.findByText("Version 0.1.0-beta.4 is available")).toBeInTheDocument();
    expect(screen.getByText("This server runs 0.1.0-beta.3.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Release notes" })).toHaveAttribute(
      "href",
      "https://github.com/framevory/framevory/releases/tag/v0.1.0-beta.4",
    );
    expect(screen.getByRole("switch", { name: "Look for new versions" })).toBeChecked();
    expect(screen.getByRole("switch", { name: "Update automatically" })).not.toBeChecked();
    const history = within(screen.getByRole("table", { name: "History" }));
    expect(history.getByText("Ada")).toBeInTheDocument();
    expect(history.getByText("Installed")).toBeInTheDocument();
    await expectAccessible();
  });

  it("starts the upgrade with the password and follows it", async () => {
    const active = updateRunOut({ state: "requested", step: "request", finished_at: null });
    const calls = renderUpdates(
      {},
      { [START]: () => Response.json(updatesOut({ active, history: [active] }), { status: 202 }) },
    );
    const dialog = await openDialog();
    expect(dialog.getByText("Search finds words inside pictures.")).toBeInTheDocument();
    expect(dialog.getByLabelText("Your password")).toHaveFocus();
    await expectAccessible();
    fireEvent.click(dialog.getByRole("button", { name: "Upgrade now" }));
    expect(await dialog.findByText("Enter your password.")).toBeInTheDocument();
    expect(await bodies(calls, START)).toEqual([]);
    fireEvent.change(dialog.getByLabelText("Your password"), { target: { value: "secret words" } });
    fireEvent.click(dialog.getByRole("button", { name: "Upgrade now" }));
    expect(
      await screen.findByRole("heading", { name: "Upgrade to 0.1.0-beta.4" }),
    ).toBeInTheDocument();
    expect(await bodies(calls, START)).toEqual([
      { version: "0.1.0-beta.4", password: "secret words" },
    ]);
  });

  it("says when the password is not correct", async () => {
    renderUpdates({}, { [START]: () => problem(401, "invalid_credentials") });
    const dialog = await openDialog();
    fireEvent.change(dialog.getByLabelText("Your password"), { target: { value: "wrong" } });
    fireEvent.click(dialog.getByRole("button", { name: "Upgrade now" }));
    expect(await dialog.findByText("The password is not correct.")).toBeInTheDocument();
    expect(dialog.getByLabelText("Your password")).toBeInvalid();
  });

  it("asks an admin without a password for a new sign-in", async () => {
    renderUpdates({ needs_password: false }, { [START]: () => problem(403, "sign_in_again") });
    const dialog = await openDialog();
    expect(dialog.queryByLabelText("Your password")).not.toBeInTheDocument();
    fireEvent.click(dialog.getByRole("button", { name: "Upgrade now" }));
    expect(await dialog.findByRole("alert")).toHaveTextContent("Sign out, sign in again");
  });

  it("stores the hour with the time zone of the browser", async () => {
    const calls = renderUpdates();
    const zone = new Intl.DateTimeFormat().resolvedOptions().timeZone;
    const automatic = await screen.findByRole("switch", { name: "Update automatically" });
    expect(screen.queryByLabelText("Hour of the update")).not.toBeInTheDocument();
    fireEvent.click(automatic);
    const hour = await screen.findByLabelText("Hour of the update");
    await waitFor(() => {
      expect(hour).toBeEnabled();
    });
    fireEvent.change(hour, { target: { value: "5" } });
    await waitFor(async () => {
      expect(await bodies(calls, SETTINGS)).toEqual([
        { check: true, automatic: true, hour: 3, time_zone: zone },
        { check: true, automatic: true, hour: 5, time_zone: zone },
      ]);
    });
  });

  it("turns the automatic updates off together with the check", async () => {
    const calls = renderUpdates({ automatic: true });
    fireEvent.click(await screen.findByRole("switch", { name: "Look for new versions" }));
    await waitFor(() => {
      expect(screen.getByRole("switch", { name: "Update automatically" })).not.toBeChecked();
    });
    expect(screen.getByRole("switch", { name: "Update automatically" })).toBeDisabled();
    expect(await bodies(calls, SETTINGS)).toEqual([
      { check: false, automatic: false, hour: 3, time_zone: "UTC" },
    ]);
  });

  it("warns about an automatic update that failed", async () => {
    renderUpdates({ automatic: true, failure: FAILED, history: [FAILED] });
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("The automatic update to 0.1.0-beta.4 failed on");
    expect(alert).toHaveTextContent("The new version did not start.");
    expect(alert).toHaveTextContent("Framevory went back to 0.1.0-beta.3, and your data is safe.");
    expect(alert).toHaveTextContent("They start again after you update by hand.");
    expect(screen.getByText("Stopped")).toBeInTheDocument();
    expect(screen.getByText("Failed, went back")).toBeInTheDocument();
    await expectAccessible();
  });

  it("shows the commands when the server has no update button", async () => {
    renderUpdates({ button: false });
    expect(await screen.findByText("sudo framevory update 0.1.0-beta.4")).toBeInTheDocument();
    expect(screen.getByText("sudo framevory update-button on")).toBeInTheDocument();
    expect(
      within(screen.getByRole("main")).queryByRole("button", { name: "Upgrade" }),
    ).not.toBeInTheDocument();
    expect(screen.getByRole("switch", { name: "Update automatically" })).toBeDisabled();
    await expectAccessible();
  });

  it("explains why there is no new version", async () => {
    renderUpdates({ available: null, check: false, check_locked: true });
    expect(await screen.findByText("Framevory 0.1.0-beta.3")).toBeInTheDocument();
    expect(screen.getByText("Framevory does not look for new versions.")).toBeInTheDocument();
    expect(screen.getByRole("switch", { name: "Look for new versions" })).toBeDisabled();
    expect(screen.getByText("No updates yet.")).toBeInTheDocument();
  });
});
