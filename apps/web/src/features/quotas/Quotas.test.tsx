import { createMemoryHistory } from "@tanstack/react-router";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { App } from "../../app/App";
import type { Schemas } from "../../lib/api/client";
import { expectAccessible } from "../../test/axe";
import { mockApi, ORGANIZATION, USER } from "../../test/mockApi";

const GIB = 1024 ** 3;
const ORG = `/api/v1/orgs/${ORGANIZATION.id}`;
const ADMIN_QUOTAS = `/api/v1/admin/organizations/${ORGANIZATION.id}/quotas`;
const NO_LIMITS: Schemas["QuotasOut"] = {
  storage_bytes: null,
  images_per_month: null,
  video_minutes_per_month: null,
  ai_cost_per_month: null,
  ai_currency: null,
  warn_percent: 80,
};

/** Return a quota status with the given limits and meters. */
function quotaStatus(quotas: Partial<Schemas["QuotasOut"]> = {}, meters: unknown[] = []) {
  return {
    quotas: { ...NO_LIMITS, ...quotas },
    period_start: "2026-12-01T00:00:00Z",
    stored_bytes: 0,
    reserved_bytes: 0,
    images: 0,
    video_seconds: 0,
    ai_cost: {},
    meters,
  };
}

/** Render a page as an organization admin who is also an instance admin. */
function renderPage(path: string, handlers: Parameters<typeof mockApi>[0]) {
  const calls = mockApi({
    "GET /api/v1/me": () => Response.json({ ...USER, is_instance_admin: true }),
    "GET /api/v1/orgs": () => Response.json([ORGANIZATION]),
    ...handlers,
  });
  render(<App history={createMemoryHistory({ initialEntries: [path] })} />);
  return calls;
}

describe("Quotas", () => {
  it("shows the limits and the use of the organization to its admins", async () => {
    renderPage("/org-admin/studio/usage", {
      [`GET ${ORG}/ai-usage`]: () =>
        Response.json({ since: "2026-11-10T00:00:00Z", totals: [], daily: [] }),
      [`GET ${ORG}/usage`]: () =>
        Response.json(
          quotaStatus({ storage_bytes: 5 * GIB, images_per_month: 1000 }, [
            {
              name: "storage",
              used: 4.5 * GIB,
              limit: 5 * GIB,
              percent: 90,
              state: "warning",
            },
            { name: "images", used: 1000, limit: 1000, percent: 100, state: "exceeded" },
          ]),
        ),
    });
    const storage = await screen.findByRole("progressbar", { name: "Storage of uploads" });
    expect(storage).toHaveAttribute("aria-valuenow", "90");
    expect(screen.getByText("4.5 GB of 5 GB")).toBeInTheDocument();
    expect(screen.getByText("Near the limit.")).toBeInTheDocument();
    expect(screen.getByText("1,000 of 1,000")).toBeInTheDocument();
    expect(screen.getByText(/^Limit reached\./)).toBeInTheDocument();
    await expectAccessible();
  });

  it("lets an instance admin set the limits of an organization", async () => {
    const calls = renderPage("/admin/organizations", {
      "GET /api/v1/admin/organizations": () => Response.json([ORGANIZATION]),
      [`GET ${ADMIN_QUOTAS}`]: () => Response.json(quotaStatus()),
      [`PUT ${ADMIN_QUOTAS}`]: async (request) => {
        const body = (await request.json()) as Partial<Schemas["QuotasOut"]>;
        return Response.json(quotaStatus(body));
      },
    });
    fireEvent.click(await screen.findByRole("button", { name: "Limits of Studio" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Limits of Studio" }));
    expect(await dialog.findByText("No limits are set for this organization.")).toBeInTheDocument();
    await expectAccessible(screen.getByRole("dialog"));
    fireEvent.input(dialog.getByLabelText("Storage (GB)"), { target: { value: "5" } });
    fireEvent.input(dialog.getByLabelText("Images per month"), { target: { value: "1000" } });
    fireEvent.input(dialog.getByLabelText("AI cost per month"), { target: { value: "10.50" } });
    fireEvent.input(dialog.getByLabelText("Currency of the AI cost"), {
      target: { value: "EUR" },
    });
    fireEvent.click(dialog.getByRole("button", { name: "Save" }));
    expect(await dialog.findByText("The limits are saved.")).toBeInTheDocument();
    const saved = calls.find((request) => request.method === "PUT");
    expect(await saved?.json()).toEqual({
      storage_bytes: 5 * GIB,
      images_per_month: 1000,
      video_minutes_per_month: null,
      ai_cost_per_month: "10.50",
      ai_currency: "EUR",
      warn_percent: 80,
    });
    expect(dialog.getByLabelText("Storage (GB)")).toHaveValue("5");
  });

  it("asks for a currency with an AI cost limit", async () => {
    const calls = renderPage("/admin/organizations", {
      "GET /api/v1/admin/organizations": () => Response.json([ORGANIZATION]),
      [`GET ${ADMIN_QUOTAS}`]: () => Response.json(quotaStatus()),
    });
    fireEvent.click(await screen.findByRole("button", { name: "Limits of Studio" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Limits of Studio" }));
    fireEvent.input(await dialog.findByLabelText("AI cost per month"), {
      target: { value: "10" },
    });
    fireEvent.input(dialog.getByLabelText("Warning at (%)"), { target: { value: "0" } });
    fireEvent.click(dialog.getByRole("button", { name: "Save" }));
    expect(await dialog.findByText(/three-letter currency code/)).toBeInTheDocument();
    expect(dialog.getByText("Enter a whole number from 1 to 100.")).toBeInTheDocument();
    await waitFor(() => {
      expect(calls.some((request) => request.method === "PUT")).toBe(false);
    });
  });
});
