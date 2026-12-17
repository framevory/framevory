import { focusManager } from "@tanstack/react-query";
import { createMemoryHistory } from "@tanstack/react-router";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { App } from "../../app/App";
import { mockApi, ORGANIZATION, POLICIES, problem, USER } from "../../test/mockApi";
import { expectAccessible } from "../../test/axe";

const ORG = `/api/v1/orgs/${ORGANIZATION.id}`;
const PUBLIC = "/api/v1/public/shares";
const TOKEN = "tok_abcdefghijklmnopqrstuvwxyz012345";
const SHARE = {
  id: "0190a000-0000-7000-8000-0000000000f1",
  target_type: "collection",
  target_id: "0190a000-0000-7000-8000-0000000000c1",
  target_name: "Launch",
  created_by: USER.id,
  created_at: "2026-12-08T10:00:00Z",
  expires_at: "2026-12-15T10:00:00Z",
  revoked_at: null,
  last_opened_at: "2026-12-09T08:00:00Z",
  open_count: 2,
  has_password: true,
  allow_download: false,
  status: "active",
};
const SHARED_ASSET = {
  id: "0190a000-0000-7000-8000-000000000101",
  name: "beach.jpg",
  media_type: "image/jpeg",
  width: 4000,
  height: 3000,
  captured_at: null,
  thumbnail_url: `${PUBLIC}/current/assets/0190a000-0000-7000-8000-000000000101/thumbnail?v=1`,
  preview_url: `${PUBLIC}/current/assets/0190a000-0000-7000-8000-000000000101/preview?v=1`,
  download_url: null,
};
const OPENED = {
  name: "Launch",
  target_type: "collection",
  expires_at: "2026-12-15T10:00:00Z",
  allow_download: false,
};

/** Open the public share page with a fragment, as a visitor without an account. */
function visit(hash: string, handlers: Parameters<typeof mockApi>[0]) {
  globalThis.history.replaceState(null, "", `/s${hash}`);
  const calls = mockApi(handlers);
  render(<App history={createMemoryHistory({ initialEntries: [`/s${hash}`] })} />);
  return calls;
}

describe("share links", () => {
  it("lists links and revokes one at once", async () => {
    vi.stubGlobal("confirm", () => true);
    let revoked = false;
    const calls = mockApi({
      "GET /api/v1/me": () => Response.json(USER),
      "GET /api/v1/orgs": () => Response.json([{ ...ORGANIZATION, role: "editor" }]),
      [`GET ${ORG}/policies`]: () => Response.json(POLICIES),
      [`GET ${ORG}/shares`]: () =>
        Response.json([{ ...SHARE, status: revoked ? "revoked" : "active" }]),
      [`DELETE ${ORG}/shares/${SHARE.id}`]: () => {
        revoked = true;
        return new Response(null, { status: 204 });
      },
    });
    render(<App history={createMemoryHistory({ initialEntries: ["/app/studio/shared"] })} />);
    const row = (await screen.findByText("Launch")).closest("tr");
    if (!row) throw new Error("row missing");
    expect(within(row).getByText("Active")).toBeInTheDocument();
    expect(within(row).getByText("Password · No downloads")).toBeInTheDocument();
    fireEvent.click(within(row).getByRole("button", { name: "Revoke the link to Launch" }));
    expect(await within(row).findByText("Revoked")).toBeInTheDocument();
    expect(calls.some((request) => request.method === "DELETE")).toBe(true);
    await expectAccessible();
  });

  it("asks visitors for the password and hides the token", async () => {
    let attempts = 0;
    const calls = visit(`#${TOKEN}`, {
      [`POST ${PUBLIC}/session`]: async (request) => {
        const body = (await request.json()) as { password: string | null };
        attempts += 1;
        if (!body.password) return problem(401, "share_password_required");
        if (body.password !== "correct horse") return problem(401, "share_password_invalid");
        return Response.json(OPENED);
      },
      [`GET ${PUBLIC}/current`]: () => Response.json(OPENED),
      [`GET ${PUBLIC}/current/assets`]: () =>
        Response.json({ items: [SHARED_ASSET], next_cursor: null }),
    });
    const password = await screen.findByLabelText("Password");
    expect(globalThis.location.hash).toBe("");
    await expectAccessible();
    fireEvent.change(password, { target: { value: "wrong one" } });
    fireEvent.click(screen.getByRole("button", { name: "Open" }));
    expect(await screen.findByText("The password is not correct.")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "correct horse" } });
    fireEvent.click(screen.getByRole("button", { name: "Open" }));
    expect(await screen.findByRole("heading", { name: "Launch" })).toBeInTheDocument();
    expect(attempts).toBe(3);
    const posted = calls.filter((request) => request.method === "POST");
    expect(((await posted[0]?.json()) as { token: string }).token).toBe(TOKEN);

    fireEvent.click(await screen.findByRole("button", { name: "View beach.jpg" }));
    const dialog = screen.getByRole("dialog", { name: "beach.jpg" });
    expect(within(dialog).getByRole("img", { name: "Preview of beach.jpg" })).toBeInTheDocument();
    expect(within(dialog).queryByRole("link", { name: "Download" })).not.toBeInTheDocument();
    await expectAccessible();
    fireEvent.keyDown(dialog, { key: "Escape" });
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("explains a revoked or expired link", async () => {
    visit(`#${TOKEN}`, {
      [`POST ${PUBLIC}/session`]: () => problem(404, "share_unavailable"),
    });
    expect(await screen.findByText("This link is not available")).toBeInTheDocument();
    expect(
      screen.getByText("The link does not exist, has expired or was revoked."),
    ).toBeInTheDocument();
  });

  it("asks to open the link again without a session", async () => {
    visit("", {
      [`GET ${PUBLIC}/current`]: () => problem(401, "share_session_required"),
    });
    expect(await screen.findByText("Open the link that you received again.")).toBeInTheDocument();
  });

  it("hides the gallery when the link is revoked while it is open", async () => {
    let revoked = false;
    visit("", {
      [`GET ${PUBLIC}/current`]: () =>
        revoked ? problem(404, "share_unavailable") : Response.json(OPENED),
      [`GET ${PUBLIC}/current/assets`]: () =>
        Response.json({ items: [SHARED_ASSET], next_cursor: null }),
    });
    expect(await screen.findByRole("button", { name: "View beach.jpg" })).toBeInTheDocument();
    revoked = true;
    focusManager.setFocused(false);
    focusManager.setFocused(true);
    expect(await screen.findByText("This link is not available")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "View beach.jpg" })).not.toBeInTheDocument();
    focusManager.setFocused(undefined);
  });

  it("hides the gallery when its items are no longer available", async () => {
    visit("", {
      [`GET ${PUBLIC}/current`]: () => Response.json(OPENED),
      [`GET ${PUBLIC}/current/assets`]: () => problem(404, "share_unavailable"),
    });
    expect(await screen.findByText("This link is not available")).toBeInTheDocument();
  });

  it("closes the link on this device", async () => {
    const calls = visit("", {
      [`GET ${PUBLIC}/current`]: () => Response.json({ ...OPENED, allow_download: true }),
      [`GET ${PUBLIC}/current/assets`]: () =>
        Response.json({
          items: [{ ...SHARED_ASSET, download_url: `${PUBLIC}/current/assets/x/download` }],
          next_cursor: null,
        }),
      [`DELETE ${PUBLIC}/session`]: () => new Response(null, { status: 204 }),
    });
    fireEvent.click(await screen.findByRole("button", { name: "View beach.jpg" }));
    expect(screen.getByRole("link", { name: "Download" })).toBeInTheDocument();
    fireEvent.keyDown(screen.getByRole("dialog"), { key: "Escape" });
    fireEvent.click(screen.getByRole("button", { name: "Close link" }));
    expect(await screen.findByText(/You closed this link on this device/)).toBeInTheDocument();
    await waitFor(() => {
      expect(calls.some((request) => request.method === "DELETE")).toBe(true);
    });
  });
});
