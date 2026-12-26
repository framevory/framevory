import { createMemoryHistory } from "@tanstack/react-router";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { App } from "../../app/App";
import { mockApi, ORGANIZATION, problem, USER } from "../../test/mockApi";
import { expectAccessible } from "../../test/axe";

const ORG = `/api/v1/orgs/${ORGANIZATION.id}`;
const GROUP = { id: "0190a000-0000-7000-8000-000000000201", name: "Photographers" };
const LOCAL = {
  id: "0190a000-0000-7000-8000-000000000301",
  kind: "local",
  name: "Archive",
  settings: { root_id: "media", subpath: "2026" },
  access: "organization",
  group_ids: [],
  permissions: "source",
  status: "error",
  last_error_code: "folder_not_found",
  last_sync_at: null,
  created_at: "2026-12-08T10:00:00Z",
};
const DRIVE = {
  ...LOCAL,
  id: "0190a000-0000-7000-8000-000000000302",
  kind: "google_drive",
  name: "Shoot",
  settings: { account: "ada@example.com", root_id: "g1", root_name: "Shoot 2026", drive_id: null },
  permissions: "upstream",
  last_error_code: "credentials_revoked",
};
const DESIGN = "group:google_drive:design@corp.test";
const APPS = "/api/v1/admin/connectors";
const REDIRECT = "https://photos.example.com/api/v1/connectors/oauth/callback";
const GOOGLE_APP = { provider: "google_drive", origin: null, client_id: null, tenant: null };
const ENTRA_APP = {
  provider: "microsoft",
  origin: "database",
  client_id: "entra-client",
  tenant: "organizations",
};
const INSTANCE_ADMIN = {
  "GET /api/v1/me": () => Response.json({ ...USER, is_instance_admin: true }),
  [`GET ${APPS}`]: () => Response.json({ redirect_uri: REDIRECT, apps: [GOOGLE_APP, ENTRA_APP] }),
};
const CONNECTORS = [
  { provider: "google_drive", configured: false },
  { provider: "microsoft", configured: true },
];

/** Render the sources page of the test organization. */
function renderSources(
  handlers: Parameters<typeof mockApi>[0] = {},
  role = "admin",
  entry = "/org-admin/studio/sources",
) {
  const calls = mockApi({
    "GET /api/v1/me": () => Response.json(USER),
    "GET /api/v1/orgs": () => Response.json([{ ...ORGANIZATION, role }]),
    [`GET ${ORG}/sources`]: () => Response.json([LOCAL]),
    [`GET ${ORG}/local-roots`]: () => Response.json([{ id: "media", display_name: "Media" }]),
    [`GET ${ORG}/groups`]: () => Response.json([GROUP]),
    [`GET ${ORG}/connectors`]: () => Response.json(CONNECTORS),
    ...handlers,
  });
  render(<App history={createMemoryHistory({ initialEntries: [entry] })} />);
  return calls;
}

describe("sources", () => {
  it("shows the state and the last error of each source", async () => {
    renderSources();
    expect(await screen.findByText("Archive")).toBeInTheDocument();
    expect(kind("Uploads").getByText("Connected")).toBeInTheDocument();
    expect(kind("Server folder").getByText("Connected")).toBeInTheDocument();
    expect(kind("Server folder").getByText(/^Error/)).toBeInTheDocument();
    expect(kind("Google Drive").getByText("Disconnected")).toBeInTheDocument();
    expect(kind("Microsoft 365").getByText("Disconnected")).toBeInTheDocument();
    expect(
      screen.getByText("The folder does not exist or Framevory cannot read it."),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Sources" })).toBeInTheDocument();
    expect(
      screen.queryByRole("heading", { name: "Recent background jobs" }),
    ).not.toBeInTheDocument();
    await expectAccessible();
  });

  it("adds a restricted server folder for selected groups", async () => {
    const calls = renderSources({
      [`POST ${ORG}/sources`]: () => Response.json(LOCAL, { status: 201 }),
    });
    const form = await openDialog("Add folder from Server folder");
    fireEvent.input(form.getByLabelText("Name"), { target: { value: "Events" } });
    fireEvent.change(form.getByLabelText("Media folder"), { target: { value: "media" } });
    fireEvent.input(form.getByLabelText("Subfolder"), { target: { value: "2026/events" } });
    fireEvent.change(form.getByLabelText("Access"), { target: { value: "restricted" } });
    fireEvent.click(await form.findByLabelText("Photographers"));
    fireEvent.click(form.getByRole("button", { name: "Add source" }));
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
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

  it("connects a cloud folder through the provider consent page", async () => {
    const assign = vi.fn();
    vi.stubGlobal("location", { origin: window.location.origin, assign });
    const calls = renderSources({
      [`POST ${ORG}/sources/connect`]: () =>
        Response.json({ authorize_url: "https://accounts.example.test/consent" }),
    });
    const form = await openDialog("Connect Microsoft 365");
    fireEvent.input(form.getByLabelText("Name"), { target: { value: "Projects" } });
    fireEvent.input(form.getByLabelText("Folder link"), {
      target: { value: "https://contoso.sharepoint.com/:f:/s/team/projects" },
    });
    fireEvent.change(form.getByLabelText("Who sees the files"), { target: { value: "source" } });
    fireEvent.click(form.getByRole("button", { name: "Connect" }));
    await waitFor(() => {
      expect(assign).toHaveBeenCalledWith("https://accounts.example.test/consent");
    });
    const connect = calls.find((request) => request.url.endsWith("/sources/connect"));
    expect(await connect?.json()).toEqual({
      provider: "microsoft",
      name: "Projects",
      folder_url: "https://contoso.sharepoint.com/:f:/s/team/projects",
      permissions: "source",
      access: "organization",
      group_ids: [],
    });
  });

  it("says why a service without an app cannot be connected", async () => {
    renderSources();
    const dialog = await openDialog("Connect Google Drive");
    expect(
      dialog.getByText(
        "This instance has no app for Google Drive yet. Ask an instance admin to add it on this page.",
      ),
    ).toBeInTheDocument();
    expect(dialog.queryByRole("button", { name: "Connect" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^App settings/ })).not.toBeInTheDocument();
  });

  it("lets an instance admin add the missing app and continue with the folder", async () => {
    let entered = false;
    const calls = renderSources({
      ...INSTANCE_ADMIN,
      [`GET ${ORG}/connectors`]: () =>
        Response.json([{ provider: "google_drive", configured: entered }, CONNECTORS[1]]),
      [`PUT ${APPS}/google_drive`]: () => {
        entered = true;
        return Response.json({ ...GOOGLE_APP, origin: "database", client_id: "client-1" });
      },
    });
    const dialog = await openDialog("Connect Google Drive");
    expect(await dialog.findByLabelText("Redirect address")).toHaveValue(REDIRECT);
    expect(dialog.queryByLabelText("Tenant")).not.toBeInTheDocument();
    fireEvent.input(dialog.getByLabelText("Client ID"), { target: { value: " client-1 " } });
    fireEvent.input(dialog.getByLabelText("Client secret"), { target: { value: "s3cret" } });
    await expectAccessible();
    fireEvent.click(dialog.getByRole("button", { name: "Save app" }));
    expect(await dialog.findByLabelText("Folder link")).toBeInTheDocument();
    const put = calls.find((request) => request.method === "PUT");
    expect(await put?.json()).toEqual({
      client_id: "client-1",
      client_secret: "s3cret",
      tenant: null,
    });
  });

  it("changes a stored app without its secret and removes it", async () => {
    vi.stubGlobal(
      "confirm",
      vi.fn(() => true),
    );
    const calls = renderSources({
      ...INSTANCE_ADMIN,
      [`PUT ${APPS}/microsoft`]: () => problem(422, "client_secret_required"),
      [`DELETE ${APPS}/microsoft`]: () => new Response(null, { status: 204 }),
    });
    const dialog = await openDialog("App settings of Microsoft 365");
    expect(await dialog.findByLabelText("Client ID")).toHaveValue("entra-client");
    expect(dialog.getByText("Leave this empty to keep the stored secret.")).toBeInTheDocument();
    fireEvent.input(dialog.getByLabelText("Tenant"), { target: { value: "contoso.com" } });
    fireEvent.click(dialog.getByRole("button", { name: "Save app" }));
    expect(await dialog.findByText("Enter the client secret of this app.")).toBeInTheDocument();
    const put = calls.find((request) => request.method === "PUT");
    expect(await put?.json()).toEqual({
      client_id: "entra-client",
      client_secret: null,
      tenant: "contoso.com",
    });
    fireEvent.click(dialog.getByRole("button", { name: "Remove app" }));
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });
    expect(calls.some((request) => request.method === "DELETE")).toBe(true);
  });

  it("shows a cloud source, reconnects it and maps an upstream group", async () => {
    const assign = vi.fn();
    vi.stubGlobal("location", { origin: window.location.origin, assign });
    const calls = renderSources({
      [`GET ${ORG}/sources`]: () => Response.json([DRIVE]),
      [`GET ${ORG}/sources/${DRIVE.id}/principals`]: () =>
        Response.json([{ principal: DESIGN, files: 2, group_ids: [] }]),
      [`GET ${ORG}/groups/${GROUP.id}/principals`]: () =>
        Response.json({ principals: ["domain:corp.test"] }),
      [`PUT ${ORG}/groups/${GROUP.id}/principals`]: async (request) =>
        Response.json(await request.json()),
      [`POST ${ORG}/sources/${DRIVE.id}/reconnect`]: () =>
        Response.json({ authorize_url: "https://accounts.example.test/again" }),
    });
    expect(await screen.findByText("ada@example.com · Shoot 2026")).toBeInTheDocument();
    expect(screen.getByText("Error · Upstream permissions")).toBeInTheDocument();
    expect(
      screen.getByText(
        "The service no longer accepts the access of this source. Select Reconnect.",
      ),
    ).toBeInTheDocument();
    expect(await screen.findByText("· 2 files")).toBeInTheDocument();
    fireEvent.click(screen.getByLabelText("Give Group design@corp.test files to Photographers"));
    await waitFor(() => {
      expect(calls.some((request) => request.method === "PUT")).toBe(true);
    });
    const put = calls.find((request) => request.method === "PUT");
    expect(await put?.json()).toEqual({ principals: ["domain:corp.test", DESIGN] });
    fireEvent.click(screen.getByRole("button", { name: "Reconnect" }));
    await waitFor(() => {
      expect(assign).toHaveBeenCalledWith("https://accounts.example.test/again");
    });
  });

  it("explains the result of a connection", async () => {
    renderSources({}, "admin", "/org-admin/studio/sources?connect_error=folder_not_found");
    expect(
      await screen.findByText("The folder does not exist or Framevory cannot read it.", {
        selector: "[role=alert] *, [role=alert]",
      }),
    ).toBeInTheDocument();
  });

  it("refuses members who are not admins", async () => {
    renderSources({}, "editor");
    expect(
      await screen.findByText("You do not have permission for this action."),
    ).toBeInTheDocument();
  });
});

/** Return queries scoped to one storage or kind of source. */
function kind(name: string) {
  const heading = screen.getByRole("heading", { level: 3, name });
  return within((heading.closest("li") ?? heading.closest("section")) as HTMLElement);
}

/** Open a dialog with a button and return queries scoped to it. */
async function openDialog(button: string) {
  const opener = await screen.findByRole("button", { name: button });
  await waitFor(() => {
    expect(opener).toBeEnabled();
  });
  fireEvent.click(opener);
  await waitFor(() => {
    expect(screen.queryByText("Loading…")).not.toBeInTheDocument();
  });
  return within(screen.getByRole("dialog"));
}

/** Return queries scoped to the card with the given heading. */
async function findForm(title: string) {
  const heading = await screen.findByRole("heading", { name: title });
  return within(heading.closest("section") as HTMLElement);
}
