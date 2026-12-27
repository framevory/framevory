import {
  byId,
  compact,
  describe,
  field,
  problem,
  required,
  set,
  storedHint,
  value,
  visible,
} from "./form.js";

const CALLBACK_PATH = "/api/v1/connectors/oauth/callback";
const DRIVES = { google_drive: "Google Drive", microsoft: "OneDrive and SharePoint" };
const NOBODY = "No organization can use it yet.";

let rows = 0;

function slug(name) {
  const text = name
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "");
  return text.slice(0, 60).replace(/-+$/, "") || "main";
}

/** Give a new folder an ID that no other folder has. */
function uniqueId(name, used) {
  const base = slug(name);
  let id = base;
  for (let number = 2; used.has(id); number += 1) id = `${base}-${number}`;
  return id;
}

function inputs(row) {
  return Object.fromEntries(
    [...row.querySelectorAll("[data-field]")].map((input) => [input.dataset.field, input]),
  );
}

function rowsOfPage() {
  return [...document.querySelectorAll("#folders .folder")];
}

export function addFolder(folder = {}) {
  const template = byId("folder-row");
  const row = template.content.firstElementChild.cloneNode(true);
  rows += 1;
  if (folder.id) row.dataset.id = folder.id;
  for (const [name, input] of Object.entries(inputs(row))) {
    const current = folder[name];
    input.id = `folder-${rows}-${name}`;
    input.value = Array.isArray(current) ? current.join(", ") : (current ?? "");
    row.querySelector(`[data-for="${name}"]`).htmlFor = input.id;
    const hint = row.querySelector(`[data-hint="${name}"]`);
    if (hint) hint.id = `${input.id}-hint`;
  }
  row.querySelector("[data-remove]").addEventListener("click", () => {
    row.remove();
    byId("add-folder").focus();
    byId("setup").dispatchEvent(new Event("change"));
  });
  byId("folders").append(row);
  for (const input of Object.values(inputs(row))) describe(input);
  return inputs(row).host_path;
}

function serverFolders() {
  const used = new Set(
    rowsOfPage()
      .map((row) => row.dataset.id)
      .filter(Boolean),
  );
  return rowsOfPage().map((row) => {
    const { host_path, name, organizations } = inputs(row);
    const path = host_path.value.trim();
    const label = name.value.trim() || path.split("/").filter(Boolean).pop() || path;
    const id = row.dataset.id ?? uniqueId(label, used);
    used.add(id);
    return {
      host_path: path,
      name: label,
      id,
      organizations: organizations.value
        .split(",")
        .map((item) => item.trim())
        .filter(Boolean),
    };
  });
}

function apps() {
  const chosen = {};
  for (const name of Object.keys(DRIVES)) {
    if (!field(`${name}_enabled`).checked) continue;
    chosen[name] = compact({
      client_id: value(`${name}_client_id`),
      client_secret: value(`${name}_client_secret`),
      tenant: name === "microsoft" ? value("microsoft_tenant") : null,
    });
  }
  return chosen;
}

export const folders = {
  id: "folders",
  title: "Folders and drives",
  errors: ["local_folders", "connectors"],

  fill({ defaults, stored }) {
    this.stored = stored;
    this.apps = defaults.connectors ?? {};
    for (const folder of defaults.local_folders ?? []) addFolder(folder);
    for (const name of Object.keys(DRIVES)) {
      const app = this.apps[name];
      set(`${name}_enabled`, Boolean(app));
      set(`${name}_client_id`, app?.client_id);
      storedHint(`${name}_client_secret`, app && stored[`${name}_client_secret`]);
    }
    set("microsoft_tenant", this.apps.microsoft?.tenant ?? "organizations");
    byId("add-folder").addEventListener("click", () => {
      addFolder().focus();
      byId("setup").dispatchEvent(new Event("change"));
    });
  },

  update() {
    const enabled = Object.keys(DRIVES).filter((name) => field(`${name}_enabled`).checked);
    for (const name of Object.keys(DRIVES)) visible(`${name}-fields`, enabled.includes(name));
    visible("drives-redirect", enabled.length > 0);
    byId("redirect-uri").textContent =
      (value("public_url") ?? "").replace(/\/+$/, "") + CALLBACK_PATH;
  },

  answers() {
    return { local_folders: serverFolders(), connectors: apps() };
  },

  problems() {
    const found = [];
    const paths = new Set();
    for (const row of rowsOfPage()) {
      const input = inputs(row).host_path;
      const path = input.value.trim().replace(/\/+$/, "");
      if (!path.startsWith("/")) {
        found.push(problem(input, "Enter a path that starts with /, for example /srv/photos."));
      } else if (paths.has(path)) {
        found.push(problem(input, "Another folder has this path."));
      }
      paths.add(path);
    }
    for (const [name, label] of Object.entries(DRIVES)) {
      if (!field(`${name}_enabled`).checked) continue;
      const same = this.apps[name]?.client_id === value(`${name}_client_id`);
      const kept = same && this.stored[`${name}_client_secret`];
      found.push(...required(`${name}_client_id`, `Enter the client ID of ${label}.`));
      if (!kept) found.push(...required(`${name}_client_secret`, "Enter the client secret."));
    }
    return found;
  },

  summary() {
    const list = serverFolders();
    const lines = list.map(({ host_path, organizations }) =>
      organizations.length
        ? `${host_path} for ${organizations.join(", ")}`
        : `${host_path}. ${NOBODY}`,
    );
    if (!list.length) lines.push("No server folder");
    for (const name of Object.keys(apps())) lines.push(`${DRIVES[name]} is ready to connect.`);
    return lines;
  },
};
