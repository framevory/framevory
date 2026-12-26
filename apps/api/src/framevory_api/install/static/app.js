"use strict";

const TOKEN_KEY = "framevory-setup-token";
const CALLBACK_PATH = "/api/v1/connectors/oauth/callback";
const CLOUD_DRIVES = ["google_drive", "microsoft"];
const MESSAGES = {
  invalid_token: "The setup address is not valid. Copy it again from the terminal.",
  token_expired: "The setup address expired. Run the installer again.",
  setup_finished: "The setup is finished. Return to the terminal.",
  invalid_request: "The request was not valid. Reload the page.",
  unavailable: "The setup server is not available. Look at the terminal.",
};

const form = document.getElementById("setup");
const statusLine = document.getElementById("status");
const result = document.getElementById("result");
const state = { token: null, data: null, checked: null };

class SetupError extends Error {}

function readToken() {
  const match = /(?:^#|&)token=([A-Za-z0-9_-]+)/.exec(location.hash);
  if (match) {
    sessionStorage.setItem(TOKEN_KEY, match[1]);
    history.replaceState(null, "", location.pathname);
  }
  return sessionStorage.getItem(TOKEN_KEY);
}

async function call(path, body) {
  const headers = { Authorization: `Bearer ${state.token}` };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  let response;
  try {
    response = await fetch(path, {
      method: body === undefined ? "GET" : "POST",
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
      cache: "no-store",
      credentials: "omit",
    });
  } catch {
    throw new SetupError("unavailable");
  }
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new SetupError(data.error || "unavailable");
  return data;
}

function field(name) {
  return form.elements.namedItem(name);
}

function value(name) {
  const text = field(name).value.trim();
  return text === "" ? null : text;
}

function set(name, current) {
  const element = field(name);
  if (element.type === "checkbox") element.checked = Boolean(current);
  else element.value = current ?? "";
}

function compact(values) {
  return Object.fromEntries(Object.entries(values).filter(([, item]) => item !== null));
}

function slug(name) {
  const text = name.trim().toLowerCase().replace(/[^a-z0-9]+/g, "-");
  return text.replace(/^-+|-+$/g, "").slice(0, 63).replace(/-+$/, "") || "main";
}

function storedHint(name, stored) {
  field(name).placeholder = stored ? "Stored; leave empty to keep it" : "";
}

function provider() {
  return state.data.providers.find((item) => item.name === field("ai_provider").value);
}

function addFolder(folder = {}) {
  const template = document.getElementById("folder-row");
  const row = template.content.firstElementChild.cloneNode(true);
  for (const input of row.querySelectorAll("[data-field]")) {
    const current = folder[input.dataset.field];
    input.value = Array.isArray(current) ? current.join(", ") : (current ?? "");
  }
  row.querySelector("[data-remove]").addEventListener("click", () => {
    row.remove();
    changed();
  });
  document.getElementById("folders").append(row);
  changed();
}

function folders() {
  return [...document.querySelectorAll("#folders .folder")].map((row) => {
    const get = (key) => row.querySelector(`[data-field="${key}"]`).value.trim();
    const path = get("host_path");
    const name = get("name") || path.replace(/\/+$/, "").split("/").pop() || path;
    const organizations = get("organizations")
      .split(",")
      .map((item) => item.trim())
      .filter(Boolean);
    return { host_path: path, name, id: get("id") || slug(name), organizations };
  });
}

function storage() {
  const type = field("storage_type").value;
  if (type !== "s3") {
    const current = state.data.defaults.storage ?? {};
    return compact({ type: "bundled", bucket: current.type === "bundled" ? current.bucket : null });
  }
  return compact({
    type,
    endpoint: value("s3_endpoint"),
    region: value("s3_region"),
    bucket: value("s3_bucket"),
    path_style: field("s3_path_style").checked,
    access_key: value("s3_access_key"),
    secret_key: value("s3_secret_key"),
  });
}

function ai() {
  const name = field("ai_provider").value;
  if (name === "keep") return { keep: true };
  const chosen = provider();
  if (!chosen) return {};
  const answers = { provider: name, models: {} };
  const baseUrl = value("ai_base_url");
  if (baseUrl && baseUrl !== chosen.default_base_url) answers.base_url = baseUrl;
  if (chosen.requires_key && value("ai_api_key")) answers.api_key = value("ai_api_key");
  for (const input of document.querySelectorAll("#ai-models input")) {
    if (input.value.trim()) answers.models[input.dataset.task] = input.value.trim();
  }
  if (answers.models.embedding) {
    answers.models.embedding_dimensions = value("ai_embedding_dimensions");
    const current = state.data.defaults.ai ?? {};
    const models = current.models ?? {};
    const same = current.provider === name && models.embedding === answers.models.embedding;
    if (same && models.embedding_profile) {
      answers.models.embedding_profile = models.embedding_profile;
    }
  }
  return answers;
}

function connectors() {
  const apps = {};
  for (const name of CLOUD_DRIVES) {
    if (!field(`${name}_enabled`).checked) continue;
    apps[name] = compact({
      client_id: value(`${name}_client_id`),
      client_secret: value(`${name}_client_secret`),
    });
  }
  if (apps.microsoft && value("microsoft_tenant")) apps.microsoft.tenant = value("microsoft_tenant");
  return apps;
}

function backup() {
  if (!field("backup_enabled").checked) {
    return compact({ enabled: false, repository: state.data.defaults.backup?.repository ?? null });
  }
  const repository = value("backup_repository");
  const answers = {
    enabled: true,
    repository,
    schedule: value("backup_schedule"),
    retention_days: value("backup_retention_days"),
  };
  if (repository?.startsWith("s3:")) {
    answers.s3_access_key = value("backup_s3_access_key");
    answers.s3_secret_key = value("backup_s3_secret_key");
  }
  return compact(answers);
}

function answers() {
  return compact({
    instance_name: value("instance_name"),
    public_url: value("public_url"),
    network: compact({
      site_address: value("site_address"),
      http_bind: value("http_bind"),
      https_bind: value("https_bind"),
    }),
    storage: storage(),
    local_folders: folders(),
    ai: ai(),
    connectors: connectors(),
    worker_concurrency: value("worker_concurrency"),
    backup: backup(),
  });
}

function renderModels() {
  const chosen = provider();
  document.getElementById("ai-fields").hidden = !chosen;
  if (!chosen) return;
  const current = state.data.defaults.ai ?? {};
  const same = current.provider === chosen.name;
  const models = same ? (current.models ?? {}) : {};
  set("ai_base_url", same && current.base_url ? current.base_url : chosen.default_base_url);
  document.getElementById("ai-key-label").hidden = !chosen.requires_key;
  set("ai_api_key", "");
  storedHint("ai_api_key", same && state.data.stored.ai_default);
  const box = document.getElementById("ai-models");
  box.replaceChildren();
  for (const task of chosen.tasks) {
    const label = document.createElement("label");
    const input = document.createElement("input");
    input.name = `model_${task}`;
    input.dataset.task = task;
    input.value = models[task] ?? "";
    label.append(`Model for ${state.data.tasks[task]} `, input);
    box.append(label);
  }
  set("ai_embedding_dimensions", models.embedding_dimensions);
}

function changed() {
  const s3 = field("storage_type").value === "s3";
  document.getElementById("s3-fields").hidden = !s3;
  const enabled = field("backup_enabled").checked;
  document.getElementById("backup-fields").hidden = !enabled;
  const remote = (value("backup_repository") ?? "").startsWith("s3:");
  document.getElementById("backup-s3-fields").hidden = !remote;
  const embedding = document.querySelector('#ai-models input[data-task="embedding"]');
  document.getElementById("ai-dimensions-label").hidden = !embedding?.value.trim();
  const drives = CLOUD_DRIVES.filter((name) => field(`${name}_enabled`).checked);
  for (const name of CLOUD_DRIVES) {
    document.getElementById(`${name}-fields`).hidden = !drives.includes(name);
  }
  document.getElementById("drives-redirect").hidden = drives.length === 0;
  document.getElementById("redirect-uri").textContent =
    (value("public_url") ?? "").replace(/\/+$/, "") + CALLBACK_PATH;
  document.querySelectorAll("#folders .folder legend").forEach((legend, index) => {
    legend.textContent = `Server folder ${index + 1}`;
  });
  document.getElementById("apply").disabled = state.checked !== JSON.stringify(answers());
}

function list(title, items) {
  const box = document.createElement("div");
  const heading = document.createElement("h3");
  heading.textContent = title;
  const entries = document.createElement("ul");
  for (const item of items) {
    const entry = document.createElement("li");
    entry.textContent = item;
    entries.append(entry);
  }
  box.append(heading, entries);
  return box;
}

function show(data, message) {
  result.replaceChildren();
  statusLine.textContent = message;
  const line = document.createElement("p");
  line.className = "message";
  line.textContent = message;
  result.append(line);
  if (data.errors?.length) result.append(list("Correct these answers", data.errors));
  if (data.results?.length) {
    const lines = data.results.map((item) => {
      const outcome = item.ok ? "ok" : `failed (${item.error_code})`;
      return `${item.name}: ${outcome}, ${item.latency_ms} ms`;
    });
    result.append(list("Connection tests", lines));
  }
  if (data.notes?.length) result.append(list("Notes", data.notes));
}

function busy(active) {
  for (const button of form.querySelectorAll("button")) button.disabled = active;
  form.setAttribute("aria-busy", String(active));
}

function failed(error) {
  const code = error instanceof SetupError ? error.message : "unavailable";
  statusLine.textContent = MESSAGES[code] ?? MESSAGES.unavailable;
  if (code !== "invalid_request") form.hidden = true;
}

async function check() {
  const current = answers();
  busy(true);
  statusLine.textContent = "Checking the answers and the connections…";
  try {
    const data = await call("/api/check", { answers: current, test: true });
    state.checked = data.valid ? JSON.stringify(current) : null;
    const failures = data.results.filter((item) => !item.ok).length;
    let message = "The answers are valid. You can apply them now.";
    if (!data.valid) message = "Some answers are not valid.";
    else if (failures) message = "Some tests failed. You can correct them or apply anyway.";
    show(data, message);
  } catch (error) {
    failed(error);
  } finally {
    busy(false);
    changed();
  }
}

async function apply() {
  const current = answers();
  if (state.checked !== JSON.stringify(current)) return;
  busy(true);
  statusLine.textContent = "Writing the configuration…";
  try {
    const data = await call("/api/apply", { answers: current });
    if (!data.applied) {
      state.checked = null;
      show({ errors: data.errors }, "Some answers are not valid.");
      busy(false);
      changed();
      return;
    }
    sessionStorage.removeItem(TOKEN_KEY);
    for (const element of form.elements) element.disabled = true;
    show(
      { notes: data.notes },
      "The configuration is written. Return to the terminal; the installer continues there.",
    );
  } catch (error) {
    failed(error);
  }
}

function fill() {
  const defaults = state.data.defaults;
  const stored = state.data.stored;
  set("instance_name", defaults.instance_name ?? "Framevory");
  set("public_url", defaults.public_url);
  const network = defaults.network ?? {};
  set("site_address", network.site_address);
  set("http_bind", network.http_bind ?? "80");
  set("https_bind", network.https_bind ?? "443");
  const current = defaults.storage ?? {};
  field("storage_type").value = current.type ?? "bundled";
  set("s3_endpoint", current.type === "s3" ? current.endpoint : "");
  set("s3_region", current.region ?? "us-east-1");
  set("s3_bucket", current.bucket ?? "framevory-media");
  set("s3_path_style", current.path_style ?? true);
  storedHint("s3_access_key", stored.storage_access_key);
  storedHint("s3_secret_key", stored.storage_secret_key);
  for (const folder of defaults.local_folders ?? []) addFolder(folder);
  const select = field("ai_provider");
  const currentAi = defaults.ai ?? {};
  if (currentAi.keep) select.append(new Option("Keep the current AI settings", "keep"));
  select.append(new Option("No AI for now", "none"));
  for (const item of state.data.providers) select.append(new Option(item.label, item.name));
  select.value = currentAi.keep ? "keep" : (currentAi.provider ?? "none");
  renderModels();
  for (const name of CLOUD_DRIVES) {
    const app = defaults.connectors?.[name];
    set(`${name}_enabled`, Boolean(app));
    set(`${name}_client_id`, app?.client_id);
    storedHint(`${name}_client_secret`, stored[`${name}_client_secret`]);
  }
  set("microsoft_tenant", defaults.connectors?.microsoft?.tenant ?? "organizations");
  set("worker_concurrency", defaults.worker_concurrency ?? 2);
  const currentBackup = defaults.backup ?? {};
  set("backup_enabled", currentBackup.enabled ?? true);
  set("backup_repository", currentBackup.repository);
  set("backup_schedule", currentBackup.schedule ?? "0 3 * * *");
  set("backup_retention_days", currentBackup.retention_days ?? 14);
  if (!currentBackup.repository && stored.backup_target) {
    field("backup_repository").placeholder = "Stored; leave empty to keep it";
  }
  storedHint("backup_s3_access_key", stored.backup_s3_access_key);
  storedHint("backup_s3_secret_key", stored.backup_s3_access_key);
}

async function start() {
  state.token = readToken();
  if (!state.token) {
    statusLine.textContent = MESSAGES.invalid_token;
    return;
  }
  try {
    state.data = await call("/api/defaults");
  } catch (error) {
    failed(error);
    return;
  }
  fill();
  form.hidden = false;
  const minutes = Math.max(1, Math.ceil(state.data.expires_in / 60));
  statusLine.textContent = `Answer the questions, then check and apply. This address expires in ${minutes} minutes.`;
  form.addEventListener("input", changed);
  form.addEventListener("change", (event) => {
    if (event.target === field("ai_provider")) renderModels();
    changed();
  });
  form.addEventListener("submit", (event) => event.preventDefault());
  document.getElementById("add-folder").addEventListener("click", () => addFolder());
  document.getElementById("check").addEventListener("click", check);
  document.getElementById("apply").addEventListener("click", apply);
  changed();
}

start();
