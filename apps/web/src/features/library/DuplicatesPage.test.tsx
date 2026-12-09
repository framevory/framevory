import { createMemoryHistory } from "@tanstack/react-router";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { App } from "../../app/App";
import { assetOut, mockApi, ORGANIZATION, USER } from "../../test/mockApi";
import { expectAccessible } from "../../test/axe";

const DUPLICATES = `/api/v1/orgs/${ORGANIZATION.id}/duplicates`;
const PAIR = {
  id: "0190a000-0000-7000-8000-0000000000d1",
  kind: "similar",
  distance: 3,
  first: assetOut("0190a000-0000-7000-8000-000000000101", "beach.jpg", "ready"),
  second: assetOut("0190a000-0000-7000-8000-000000000102", "beach copy.jpg", "ready"),
  created_at: "2026-12-08T10:00:00Z",
};

/** Render the duplicates page for a role with a list of pairs. */
function renderDuplicates(role: string, pairs: (typeof PAIR)[]) {
  let items = pairs;
  const calls = mockApi({
    "GET /api/v1/me": () => Response.json(USER),
    "GET /api/v1/orgs": () => Response.json([{ ...ORGANIZATION, role }]),
    [`GET ${DUPLICATES}`]: () => Response.json({ items, next_cursor: null }),
    [`POST ${DUPLICATES}/${PAIR.id}/dismiss`]: () => {
      items = [];
      return new Response(null, { status: 204 });
    },
  });
  render(<App history={createMemoryHistory({ initialEntries: ["/app/studio/duplicates"] })} />);
  return calls;
}

describe("duplicates", () => {
  it("lists pairs and lets editors dismiss them", async () => {
    const calls = renderDuplicates("editor", [PAIR]);
    expect(await screen.findByText("Similar pictures")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "beach copy.jpg" })).toHaveAttribute(
      "href",
      `/app/studio/assets/${PAIR.second.id}`,
    );
    expect(screen.getByRole("link", { name: "Duplicates" })).toHaveAttribute(
      "aria-current",
      "page",
    );
    fireEvent.click(
      screen.getByRole("button", { name: "Mark beach.jpg and beach copy.jpg as not duplicates" }),
    );
    expect(await screen.findByText("Framevory found no possible duplicates.")).toBeInTheDocument();
    await waitFor(() => {
      expect(calls.some((request) => request.method === "POST")).toBe(true);
    });
    await expectAccessible();
  });

  it("does not let viewers dismiss pairs", async () => {
    renderDuplicates("viewer", [PAIR]);
    expect(await screen.findByText("Similar pictures")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /not duplicates/ })).not.toBeInTheDocument();
  });
});
