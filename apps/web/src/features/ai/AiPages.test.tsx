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
const HOSTED = { requires_key: true, self_hosted: false, tasks: ["vision", "assistant"] };
const INSTANCE = {
  editable: true,
  mode: "hybrid",
  policy_origin: "config",
  providers: [
    { ...HOSTED, provider: "anthropic", default_base_url: "https://api.anthropic.com/v1" },
    { ...HOSTED, provider: "openai", default_base_url: "https://api.openai.com/v1" },
    {
      provider: "ollama",
      default_base_url: null,
      requires_key: false,
      self_hosted: true,
      tasks: ["vision", "assistant"],
    },
  ],
  connections: [
    {
      id: "openai",
      provider: "openai",
      name: null,
      base_url: "https://api.openai.com/v1",
      has_key: true,
      origin: "config",
      in_config: true,
      tasks: ["vision"],
    },
    {
      id: "server-1",
      provider: "ollama",
      name: "Studio server",
      base_url: LOCAL,
      has_key: false,
      origin: "database",
      in_config: false,
      tasks: ["vision"],
    },
  ],
  allow_org_overrides: true,
  org_providers: ["openai", "ollama"],
  org_endpoints: [LOCAL],
  tasks: [
    {
      task: "vision",
      origin: "database",
      endpoint: { ...OPENAI_KEYED, connection_id: "openai" },
      limits: LIMITS,
      fallback: {
        provider: "ollama",
        model: "qwen3-vl",
        base_url: LOCAL,
        has_key: false,
        connection_id: "server-1",
      },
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
const SEARCH = {
  editable: true,
  origin: "config",
  method: "combined",
  compared_files: 30,
  embeddings_ready: false,
  ai_ready: true,
  largest_library: 1240,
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

/** Return the row or the card whose heading has a name. */
async function findCard(name: string) {
  const heading = await screen.findByRole("heading", { name });
  const box = heading.closest<HTMLElement>("li") ?? heading.closest("section");
  if (!box) throw new Error(`No card named ${name}`);
  return within(box);
}

/** Open the form for an organization provider of image descriptions. */
async function openOverride() {
  fireEvent.click(
    await screen.findByRole("button", { name: "Use own provider for Image descriptions" }),
  );
  return within(screen.getByRole("form", { name: "Organization provider for Image descriptions" }));
}

/** Render a page as a signed-in organization admin who is also an instance admin. */
function renderPage(path: string, handlers: Parameters<typeof mockApi>[0] = {}) {
  const calls = mockApi({
    "GET /api/v1/me": () => Response.json({ ...USER, is_instance_admin: true }),
    "GET /api/v1/orgs": () => Response.json([ORGANIZATION]),
    "GET /api/v1/admin/providers": () => Response.json(INSTANCE),
    "GET /api/v1/admin/search": () => Response.json(SEARCH),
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
    expect(card.getByText("Entered on this page")).toBeInTheDocument();
    expect((await findCard("Assistant")).getByText("No provider")).toBeInTheDocument();
    fireEvent.click(card.getByRole("button", { name: "Test Image descriptions" }));
    expect(await card.findByText(/answered in 420 ms/)).toBeInTheDocument();
    expect(card.getByText(/The AI provider is not available/)).toBeInTheDocument();
    expect(card.getByText("Provider message: connection refused")).toBeInTheDocument();
    await expectAccessible();
  });

  it("connects a hosted provider with its key and a fixed address", async () => {
    const calls = renderPage("/admin/providers", {
      "POST /api/v1/admin/providers/connections": () => Response.json(INSTANCE, { status: 201 }),
    });
    const card = await findCard("Providers");
    expect(card.getByText("Ollama · Studio server")).toBeInTheDocument();
    expect(card.getAllByText("Connected")).toHaveLength(2);
    fireEvent.click(card.getByRole("button", { name: "Add a provider" }));
    expect(card.queryByRole("menuitem", { name: "OpenAI" })).not.toBeInTheDocument();
    fireEvent.click(card.getByRole("menuitem", { name: "Anthropic" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Connect Anthropic" }));
    expect(dialog.getByText("https://api.anthropic.com/v1")).toBeInTheDocument();
    expect(dialog.queryByRole("textbox", { name: "Address" })).not.toBeInTheDocument();
    await expectAccessible();
    fireEvent.input(dialog.getByLabelText("API key"), { target: { value: "entered-key" } });
    fireEvent.click(dialog.getByRole("button", { name: "Test and save" }));
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });
    const saved = calls.find((request) => request.method === "POST");
    expect(await saved?.json()).toEqual({
      provider: "anthropic",
      name: null,
      base_url: null,
      api_key: "entered-key",
    });
  });

  it("selects a model from the list that the provider gives", async () => {
    const calls = renderPage("/admin/providers", {
      "GET /api/v1/admin/providers/connections/openai/models": () =>
        Response.json({ models: [{ id: "gpt-new", name: "GPT New" }] }),
      "PUT /api/v1/admin/providers/tasks/assistant": () => problem(422, "ai_model_refused"),
    });
    const card = await findCard("Assistant");
    fireEvent.click(card.getByRole("button", { name: "Set up Assistant" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Set up Assistant" }));
    expect(await dialog.findByRole("option", { name: "GPT New (gpt-new)" })).toBeInTheDocument();
    fireEvent.click(dialog.getByRole("button", { name: "Test and save" }));
    expect(await dialog.findByText("This field is required.")).toBeInTheDocument();
    fireEvent.change(dialog.getByLabelText("Model"), { target: { value: "gpt-new" } });
    await expectAccessible();
    fireEvent.click(dialog.getByRole("button", { name: "Test and save" }));
    expect(await dialog.findByText(/The model did not pass the test/)).toBeInTheDocument();
    const saved = calls.find((request) => request.method === "PUT");
    expect(await saved?.json()).toEqual({
      connection_id: "openai",
      model: "gpt-new",
      fallback: null,
      pricing: null,
    });
  });

  it("accepts a typed model when the provider gives no list", async () => {
    const calls = renderPage("/admin/providers", {
      "GET /api/v1/admin/providers/connections/openai/models": () =>
        Response.json({ models: [{ id: "gpt-new", name: null }] }),
      "GET /api/v1/admin/providers/connections/server-1/models": () =>
        problem(502, "ai_request_rejected"),
      "PUT /api/v1/admin/providers/tasks/vision": () => Response.json(INSTANCE),
    });
    const card = await findCard("Image descriptions");
    fireEvent.click(card.getByRole("button", { name: "Change Image descriptions" }));
    const dialog = within(await screen.findByRole("dialog"));
    expect(await dialog.findByText(/You can type the model ID/)).toBeInTheDocument();
    expect(dialog.getByLabelText("Fallback model")).toHaveValue("qwen3-vl");
    fireEvent.input(dialog.getByLabelText("Fallback model"), { target: { value: "my-model" } });
    await dialog.findByRole("option", { name: "gpt-new" });
    fireEvent.change(dialog.getByLabelText("Model"), { target: { value: "::type-an-id" } });
    fireEvent.input(dialog.getByLabelText("Model"), { target: { value: "gpt-secret-preview" } });
    fireEvent.click(dialog.getByRole("button", { name: "Test and save" }));
    await waitFor(() => {
      expect(calls.some((request) => request.method === "PUT")).toBe(true);
    });
    const saved = calls.find((request) => request.method === "PUT");
    expect(await saved?.json()).toEqual({
      connection_id: "openai",
      model: "gpt-secret-preview",
      fallback: { connection_id: "server-1", model: "my-model" },
      pricing: INSTANCE.tasks[0]?.pricing,
    });
  });

  it("changes the policy and keeps only providers that the mode permits", async () => {
    const calls = renderPage("/admin/providers", {
      "PUT /api/v1/admin/providers/policy": () => Response.json(INSTANCE),
    });
    const card = await findCard("Instance policy");
    fireEvent.click(card.getByRole("button", { name: "Edit the instance policy" }));
    const dialog = within(await screen.findByRole("dialog"));
    fireEvent.change(dialog.getByLabelText("Mode"), { target: { value: "external" } });
    expect(dialog.queryByLabelText("Ollama")).not.toBeInTheDocument();
    fireEvent.click(dialog.getByLabelText("Anthropic"));
    fireEvent.click(dialog.getByRole("button", { name: "Save" }));
    await waitFor(() => {
      expect(calls.some((request) => request.method === "PUT")).toBe(true);
    });
    const saved = calls.find((request) => request.method === "PUT");
    expect(await saved?.json()).toEqual({
      mode: "external",
      allow_org_overrides: true,
      org_providers: ["anthropic", "openai"],
      org_endpoints: [LOCAL],
    });
  });

  it("warns about a large library and compares more files", async () => {
    const calls = renderPage("/admin/providers", {
      "PUT /api/v1/admin/search": () =>
        Response.json({ ...SEARCH, origin: "database", method: "ai", compared_files: 200 }),
    });
    const card = await findCard("Search method");
    expect(await card.findByRole("radio", { name: "Embeddings and AI" })).toBeChecked();
    expect(card.getByText(/No embedding model is configured/)).toBeInTheDocument();
    expect(card.getByText(/1,240 files, but the AI model compares only 30/)).toHaveTextContent(
      "Add an embedding model in the configuration file, or increase the number of files.",
    );
    expect(card.getAllByText("Pros")).toHaveLength(3);
    expect(card.getByRole("radio", { name: "Embeddings only" })).toBeDisabled();
    expect(card.getByText(/up to about 10,500 tokens/)).toBeInTheDocument();
    await expectAccessible();
    expect(card.queryByRole("button", { name: "Save the search method" })).not.toBeInTheDocument();
    fireEvent.click(card.getByRole("radio", { name: "AI only" }));
    const files = card.getByLabelText("Files that the AI model compares for one search");
    fireEvent.change(files, { target: { value: "500" } });
    fireEvent.click(card.getByRole("button", { name: "Save the search method" }));
    expect(card.getByText("Enter a whole number from 5 to 200.")).toBeInTheDocument();
    expect(calls.some((request) => request.method === "PUT")).toBe(false);
    fireEvent.change(files, { target: { value: "200" } });
    fireEvent.click(card.getByRole("button", { name: "Save the search method" }));
    expect(
      await card.findByRole("button", { name: "Use the configuration file" }),
    ).toBeInTheDocument();
    expect(files).toHaveValue(200);
    const saved = calls.find((request) => request.method === "PUT");
    expect(await saved?.json()).toEqual({ method: "ai", compared_files: 200 });
  });

  it("does not warn when embeddings search the complete library", async () => {
    const ready = { ...SEARCH, embeddings_ready: true };
    const calls = renderPage("/admin/providers", {
      "GET /api/v1/admin/search": () => Response.json(ready),
      "PUT /api/v1/admin/search": () =>
        Response.json({ ...ready, origin: "database", method: "embeddings" }),
    });
    const card = await findCard("Search method");
    const comparison = await card.findByRole("radio", { name: "AI only" });
    expect(screen.queryByText(/Search can miss files/)).not.toBeInTheDocument();
    fireEvent.click(comparison);
    expect(card.getByText(/Select Embeddings and AI, or increase/)).toBeVisible();
    fireEvent.click(card.getByRole("radio", { name: "Embeddings only" }));
    expect(card.queryByLabelText(/Files that the AI model compares/)).not.toBeInTheDocument();
    fireEvent.click(card.getByRole("button", { name: "Save the search method" }));
    expect(
      await card.findByRole("button", { name: "Use the configuration file" }),
    ).toBeInTheDocument();
    expect(card.getByRole("radio", { name: "Embeddings only" })).toBeChecked();
    const saved = calls.find((request) => request.method === "PUT");
    expect(await saved?.json()).toEqual({ method: "embeddings", compared_files: 30 });
  });

  it("shows locked settings without buttons that change them", async () => {
    renderPage("/admin/providers", {
      "GET /api/v1/admin/providers": () => Response.json({ ...INSTANCE, editable: false }),
      "GET /api/v1/admin/search": () => Response.json({ ...SEARCH, editable: false }),
    });
    expect(await screen.findByText(/The configuration file locks these settings/)).toBeVisible();
    expect(await screen.findByText("30 files for each search")).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /^(Edit|Connect|Change|Set up|Add|Save)/ }),
    ).not.toBeInTheDocument();
  });

  it("loads the models of an organization account", async () => {
    const calls = renderPage("/org-admin/studio/ai", {
      [`POST ${ORG}/ai/vision/models`]: () =>
        Response.json({ models: [{ id: "gpt-new", name: null }] }),
    });
    const form = await openOverride();
    fireEvent.input(form.getByLabelText("API key"), { target: { value: "org-key" } });
    fireEvent.click(form.getByRole("button", { name: "Load the models" }));
    expect(await form.findByRole("option", { name: "gpt-new" })).toBeInTheDocument();
    const asked = calls.find((request) => request.method === "POST");
    expect(await asked?.json()).toEqual({
      provider: "openai",
      base_url: null,
      api_key: "org-key",
    });
  });

  it("saves an organization provider without sending an empty key", async () => {
    const calls = renderPage("/org-admin/studio/ai", {
      [`PUT ${ORG}/ai/vision`]: () => Response.json(ORG_AI),
    });
    const form = await openOverride();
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
    const form = await openOverride();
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
