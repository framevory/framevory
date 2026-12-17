import { createMemoryHistory } from "@tanstack/react-router";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { App } from "../../app/App";
import { mockApi, ORGANIZATION, problem, USER } from "../../test/mockApi";
import { expectAccessible } from "../../test/axe";

const ORG = `/api/v1/orgs/${ORGANIZATION.id}`;
const LOCAL = "http://ollama:11434";
const LIMITS = {
  timeout_seconds: 60,
  max_retries: 2,
  requests_per_minute: 120,
  max_input_bytes: 20 * 1024 * 1024,
  max_output_tokens: 1024,
};
const OPENAI_KEYED = { provider: "openai", model: "vision-model", base_url: null, has_key: true };
const INSTANCE = {
  mode: "hybrid",
  allow_org_overrides: true,
  org_providers: ["openai", "ollama"],
  org_endpoints: [LOCAL],
  tasks: [
    {
      task: "vision",
      endpoint: OPENAI_KEYED,
      limits: LIMITS,
      fallback: { provider: "ollama", model: "qwen3-vl", base_url: LOCAL, has_key: false },
      pricing: {
        currency: "EUR",
        input_per_million_tokens: "2.5",
        output_per_million_tokens: "10",
      },
      profile: null,
      dimensions: null,
    },
  ],
};
const ORG_AI = {
  mode: "hybrid",
  endpoints: [LOCAL],
  tasks: [
    {
      task: "vision",
      instance: OPENAI_KEYED,
      override: null,
      override_allowed: true,
      override_blocked: false,
      providers: ["openai", "ollama"],
    },
    {
      task: "embedding",
      instance: { provider: "openai", model: "embed", base_url: null, has_key: true },
      override: null,
      override_allowed: false,
      override_blocked: false,
      providers: [],
    },
    {
      task: "assistant",
      instance: null,
      override: { provider: "ollama", model: "llama", base_url: LOCAL, has_key: false },
      override_allowed: false,
      override_blocked: true,
      providers: [],
    },
  ],
};

/** Return the card whose heading has a name. */
async function findCard(name: string) {
  const section = (await screen.findByRole("heading", { name })).closest("section");
  if (!section) throw new Error(`No card named ${name}`);
  return within(section);
}

/** Render a page as a signed-in organization admin who is also an instance admin. */
function renderPage(path: string, handlers: Parameters<typeof mockApi>[0] = {}) {
  const calls = mockApi({
    "GET /api/v1/me": () => Response.json({ ...USER, is_instance_admin: true }),
    "GET /api/v1/orgs": () => Response.json([ORGANIZATION]),
    "GET /api/v1/admin/providers": () => Response.json(INSTANCE),
    [`GET ${ORG}/ai`]: () => Response.json(ORG_AI),
    ...handlers,
  });
  render(<App history={createMemoryHistory({ initialEntries: [path] })} />);
  return calls;
}

describe("AI providers", () => {
  it("shows the instance defaults and the result of a test", async () => {
    renderPage("/admin/providers", {
      "POST /api/v1/admin/providers/vision/test": () =>
        Response.json([
          {
            task: "vision",
            provider: "openai",
            model: "vision-model",
            configured_by: "instance",
            fallback: false,
            ok: true,
            latency_ms: 420,
            error_code: null,
            detail: null,
          },
          {
            task: "vision",
            provider: "ollama",
            model: "qwen3-vl",
            configured_by: "instance",
            fallback: true,
            ok: false,
            latency_ms: 3,
            error_code: "ai_unavailable",
            detail: "connection refused",
          },
        ]),
    });
    const card = await findCard("Image descriptions");
    expect(card.getByText(/OpenAI · vision-model · key stored/)).toBeInTheDocument();
    expect(card.getByText(/120 requests per minute/)).toBeInTheDocument();
    expect(card.getByText("2.5 input, 10 output (EUR)")).toBeInTheDocument();
    expect(screen.getByText("Search embeddings, Assistant, Transcription")).toBeInTheDocument();
    fireEvent.click(card.getByRole("button", { name: "Test" }));
    expect(await card.findByText(/answered in 420 ms/)).toBeInTheDocument();
    expect(card.getByText(/The AI provider is not available/)).toBeInTheDocument();
    expect(card.getByText("Provider message: connection refused")).toBeInTheDocument();
    await expectAccessible();
  });

  it("saves an organization provider without sending an empty key", async () => {
    const calls = renderPage("/org-admin/studio/ai", {
      [`PUT ${ORG}/ai/vision`]: () => Response.json(ORG_AI),
    });
    const form = within(
      await screen.findByRole("form", { name: "Organization provider for Image descriptions" }),
    );
    fireEvent.change(form.getByLabelText("Provider"), { target: { value: "ollama" } });
    fireEvent.input(form.getByLabelText("Model"), { target: { value: "qwen3-vl" } });
    fireEvent.change(form.getByLabelText("Address"), { target: { value: LOCAL } });
    fireEvent.click(form.getByRole("button", { name: "Save" }));
    await waitFor(() => {
      expect(calls.some((request) => request.method === "PUT")).toBe(true);
    });
    const saved = calls.find((request) => request.method === "PUT");
    expect(await saved?.json()).toEqual({
      provider: "ollama",
      model: "qwen3-vl",
      base_url: LOCAL,
      api_key: null,
    });
    expect(screen.getByText(/search vectors stay compatible/)).toBeInTheDocument();
  });

  it("warns about a blocked override and offers the instance default", async () => {
    const calls = renderPage("/org-admin/studio/ai", {
      [`DELETE ${ORG}/ai/assistant`]: () => new Response(null, { status: 204 }),
      [`PUT ${ORG}/ai/vision`]: () => problem(403, "provider_not_allowed"),
    });
    const card = await findCard("Assistant");
    expect(card.getByText(/no longer allows this organization provider/)).toBeInTheDocument();
    expect(card.getByText(/Organization provider: Ollama · llama/)).toBeInTheDocument();
    fireEvent.click(card.getByRole("button", { name: "Use the instance default" }));
    await waitFor(() => {
      expect(calls.some((request) => request.method === "DELETE")).toBe(true);
    });
    const form = within(
      screen.getByRole("form", { name: "Organization provider for Image descriptions" }),
    );
    fireEvent.input(form.getByLabelText("Model"), { target: { value: "x" } });
    fireEvent.click(form.getByRole("button", { name: "Save" }));
    expect(
      await form.findByText("The instance policy does not allow this provider."),
    ).toBeInTheDocument();
  });

  it("lists usage with costs and reloads for another period", async () => {
    const calls = renderPage("/org-admin/studio/usage", {
      [`GET ${ORG}/usage`]: () =>
        Response.json({
          quotas: {
            storage_bytes: null,
            images_per_month: null,
            video_minutes_per_month: null,
            ai_cost_per_month: null,
            ai_currency: null,
            warn_percent: 80,
          },
          period_start: "2026-12-01T00:00:00Z",
          stored_bytes: 0,
          reserved_bytes: 0,
          images: 0,
          video_seconds: 0,
          ai_cost: {},
          meters: [],
        }),
      [`GET ${ORG}/ai-usage`]: () =>
        Response.json({
          since: "2026-11-08T00:00:00Z",
          totals: [
            {
              task: "vision",
              provider: "openai",
              model: "vision-model",
              configured_by: "instance",
              requests: 1200,
              failures: 3,
              input_tokens: 480000,
              output_tokens: 96000,
              audio_ms: 0,
              estimated_cost: "2.16",
              currency: "EUR",
            },
          ],
          daily: [
            {
              day: "2026-12-07",
              requests: 1200,
              failures: 3,
              input_tokens: 480000,
              output_tokens: 96000,
            },
          ],
        }),
    });
    expect(await screen.findByText("€2.16")).toBeInTheDocument();
    expect(screen.getByText("No limits are set for this organization.")).toBeInTheDocument();
    expect(screen.getAllByText("480,000")).toHaveLength(2);
    expect(screen.getByText("Dec 7, 2026")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Period"), { target: { value: "7" } });
    await waitFor(() => {
      expect(calls.some((request) => request.url.endsWith("days=7"))).toBe(true);
    });
  });
});
