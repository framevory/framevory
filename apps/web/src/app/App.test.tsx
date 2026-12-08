import { createMemoryHistory } from "@tanstack/react-router";
import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { App } from "./App";

/** Render the app at the root path. */
function renderHome() {
  render(<App history={createMemoryHistory({ initialEntries: ["/"] })} />);
}

describe("home page", () => {
  it("shows the API as online when the health check succeeds", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(Response.json({ status: "ok" })));
    renderHome();
    expect(await screen.findByText("Online")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Framevory" })).toBeInTheDocument();
  });

  it("shows the API as unavailable when the health check fails", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(null, { status: 502 })));
    renderHome();
    expect(await screen.findByText("Unavailable")).toBeInTheDocument();
  });
});
