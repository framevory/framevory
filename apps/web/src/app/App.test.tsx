import { createMemoryHistory } from "@tanstack/react-router";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { mockApi, ORGANIZATION, problem, USER } from "../test/mockApi";
import { expectAccessible } from "../test/axe";
import { App } from "./App";

/** Render the app at a path and return its history. */
function renderAt(path: string) {
  const history = createMemoryHistory({ initialEntries: [path] });
  render(<App history={history} />);
  return history;
}

/** Type into the field with the given label once it is shown. */
async function type(label: string, value: string) {
  fireEvent.input(await screen.findByLabelText(label), { target: { value } });
}

afterEach(() => {
  window.location.hash = "";
  document.cookie = "fv_csrf=; expires=Thu, 01 Jan 1970 00:00:00 GMT";
  sessionStorage.clear();
});

describe("entry routing", () => {
  it("sends a fresh instance to setup and explains how to get a link", async () => {
    mockApi({ "GET /api/v1/setup/status": () => Response.json({ setup_required: true }) });
    renderAt("/");
    expect(await screen.findByText(/framevory-admin setup-token/)).toBeInTheDocument();
    await expectAccessible();
  });

  it("sends anonymous visitors to sign-in", async () => {
    mockApi({
      "GET /api/v1/setup/status": () => Response.json({ setup_required: false }),
      "GET /api/v1/me": () => problem(401, "not_authenticated"),
      "GET /api/v1/auth/oidc/providers": () => Response.json([]),
    });
    renderAt("/");
    expect(
      await screen.findByRole("heading", { name: "Sign in to Framevory" }),
    ).toBeInTheDocument();
    await expectAccessible();
  });
});

describe("sign-in", () => {
  it("shows the version, the license, the source code and the third-party licenses", async () => {
    mockApi({
      "GET /api/v1/auth/oidc/providers": () => Response.json([]),
      "GET /api/v1/about": () =>
        Response.json({
          name: "Framevory",
          version: "1.2.3",
          license: "AGPL-3.0-only",
          source_url: "https://code.example.com/framevory",
        }),
    });
    renderAt("/login");
    expect(await screen.findByText(/Framevory 1\.2\.3 · AGPL-3\.0-only/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Source code" })).toHaveAttribute(
      "href",
      "https://code.example.com/framevory",
    );
    expect(screen.getByRole("link", { name: "Third-party licenses" })).toHaveAttribute(
      "href",
      "/third-party-licenses.txt",
    );
  });

  it("shows a clear message for wrong credentials", async () => {
    mockApi({
      "GET /api/v1/auth/oidc/providers": () =>
        Response.json([{ id: "corp", display_name: "Corp SSO" }]),
      "POST /api/v1/auth/login": () => problem(401, "invalid_credentials"),
    });
    renderAt("/login");
    expect(await screen.findByRole("link", { name: "Sign in with Corp SSO" })).toHaveAttribute(
      "href",
      "/api/v1/auth/oidc/corp/start",
    );
    await type("Email", "ada@example.com");
    await type("Password", "wrong");
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(
      await screen.findByText("The email address or password is not correct."),
    ).toBeInTheDocument();
  });

  it("opens the first organization after signing in", async () => {
    let signedIn = false;
    mockApi({
      "GET /api/v1/auth/oidc/providers": () => Response.json([]),
      "POST /api/v1/auth/login": () => {
        signedIn = true;
        return Response.json({
          user: USER,
          csrf_token: "csrf",
          expires_at: "2027-01-01T00:00:00Z",
        });
      },
      "GET /api/v1/setup/status": () => Response.json({ setup_required: false }),
      "GET /api/v1/me": () => (signedIn ? Response.json(USER) : problem(401, "not_authenticated")),
      "GET /api/v1/orgs": () => Response.json([ORGANIZATION]),
      [`GET /api/v1/orgs/${ORGANIZATION.id}/home`]: () =>
        Response.json({
          recent: [],
          favorites: [],
          collections: [],
          events: [],
          suggestion_count: 0,
          failed_count: 0,
          source_problems: [],
        }),
    });
    renderAt("/login");
    await type("Email", "ada@example.com");
    await type("Password", "correct horse battery");
    fireEvent.click(await screen.findByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("heading", { level: 1, name: "Home" })).toBeInTheDocument();
    expect(await screen.findByText("Your library is empty")).toBeInTheDocument();
  });

  it("returns to the requested page after signing in", async () => {
    let signedIn = false;
    mockApi({
      "GET /api/v1/auth/oidc/providers": () => Response.json([]),
      "POST /api/v1/auth/login": () => {
        signedIn = true;
        return Response.json({
          user: USER,
          csrf_token: "csrf",
          expires_at: "2027-01-01T00:00:00Z",
        });
      },
      "GET /api/v1/me": () => (signedIn ? Response.json(USER) : problem(401, "not_authenticated")),
      "GET /api/v1/orgs": () => Response.json([ORGANIZATION]),
      [`GET /api/v1/orgs/${ORGANIZATION.id}/assets`]: () =>
        Response.json({ items: [], next_cursor: null }),
    });
    const history = renderAt("/app/studio/library");
    expect(
      await screen.findByRole("heading", { name: "Sign in to Framevory" }),
    ).toBeInTheDocument();
    expect(history.location.search).toBe("?redirect=%2Fapp%2Fstudio%2Flibrary");
    await type("Email", "ada@example.com");
    await type("Password", "correct horse battery");
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("heading", { name: "Library" })).toBeInTheDocument();
    expect(history.location.pathname).toBe("/app/studio/library");
  });

  it("explains an unlinked external account", async () => {
    mockApi({ "GET /api/v1/auth/oidc/providers": () => Response.json([]) });
    renderAt("/login?error=oidc_unmapped");
    expect(await screen.findByText(/not linked to a Framevory user/)).toBeInTheDocument();
  });
});

describe("one-time links", () => {
  it("completes setup with the token from the link and hides it from the address bar", async () => {
    window.location.hash = "#token=setup-token-value-0123456789";
    const calls = mockApi({
      "GET /api/v1/setup/status": () => Response.json({ setup_required: true }),
      "POST /api/v1/setup/complete": () =>
        Response.json({
          user: { ...USER, is_instance_admin: true },
          csrf_token: "c",
          expires_at: "2027-01-01T00:00:00Z",
        }),
    });
    renderAt("/setup");
    await type("Name", "Ada");
    await type("Email", "ada@example.com");
    await type("Password", "a long enough passphrase");
    await type("Organization name", "My Studio");
    expect(screen.getByText(/Its address is .*\/app\/my-studio\./)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Change the address" }));
    expect(screen.getByLabelText("Organization address")).toHaveValue("my-studio");
    await type("Organization address", "studio-one");
    await type("Organization name", "My Studio Ltd");
    expect(window.location.hash).toBe("");
    fireEvent.click(screen.getByRole("button", { name: "Create account" }));
    await waitFor(() => {
      expect(calls.some((request) => request.url.endsWith("/setup/complete"))).toBe(true);
    });
    const request = calls.find((item) => item.url.endsWith("/setup/complete"));
    expect(await request?.json()).toMatchObject({
      token: "setup-token-value-0123456789",
      organization_name: "My Studio Ltd",
      organization_slug: "studio-one",
    });
  });

  it("lets an invited person create an account and sends the CSRF cookie as a header", async () => {
    window.location.hash = "#token=invitation-token-0123456789";
    document.cookie = "fv_csrf=cookie-csrf-token";
    const calls = mockApi({
      "GET /api/v1/me": () => problem(401, "not_authenticated"),
      "POST /api/v1/invitations/preview": () =>
        Response.json({
          organization_name: "Studio",
          email: "new@example.com",
          role: "editor",
          expires_at: "2027-01-01T00:00:00Z",
        }),
      "POST /api/v1/invitations/accept": () => problem(422, "invalid_invitation"),
    });
    renderAt("/invite");
    expect(
      await screen.findByText(
        "You are invited to Studio as Editor with the address new@example.com.",
      ),
    ).toBeInTheDocument();
    await expectAccessible();
    await type("Name", "New Person");
    await type("Password", "a long enough passphrase");
    fireEvent.click(screen.getByRole("button", { name: "Create account and join" }));
    expect(await screen.findByText(/has expired or was already used/)).toBeInTheDocument();
    const accept = calls.find((item) => item.url.endsWith("/invitations/accept"));
    expect(accept?.headers.get("X-CSRF-Token")).toBe("cookie-csrf-token");
    expect(await accept?.json()).toMatchObject({
      token: "invitation-token-0123456789",
      display_name: "New Person",
    });
  });
});
