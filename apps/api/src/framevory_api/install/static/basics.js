import {
  byId,
  compact,
  field,
  isAddress,
  problem,
  required,
  set,
  storedHint,
  value,
  visible,
} from "./form.js";

const BIND = /^((\d{1,3}\.){3}\d{1,3}:)?\d{1,5}$/;
const HTTPS_HINT =
  "Framevory gets the https certificate automatically. Ports 80 and 443 must be open to the internet.";
const HTTP_HINT =
  "An http address is not encrypted. Use it only for a test or in your own network.";

function wrongAddress(name, text) {
  const current = value(name);
  return current && !isAddress(current) ? [problem(field(name), text)] : [];
}

function wrongPort(name) {
  const current = value(name);
  if (current && BIND.test(current)) return [];
  return [problem(field(name), "Enter a port, for example 8080 or 127.0.0.1:8080.")];
}

/** Open the closed group around a field, so that its error shows. */
function open(problems) {
  for (const { input } of problems) input.closest("details")?.setAttribute("open", "");
  return problems;
}

export const address = {
  id: "address",
  title: "Address",
  errors: ["instance", "public_url", "network", "worker_concurrency"],

  fill({ defaults }) {
    const network = defaults.network ?? {};
    set("instance_name", defaults.instance_name ?? "Framevory");
    set("public_url", defaults.public_url);
    set("site_address", network.site_address);
    set("http_bind", network.http_bind ?? "80");
    set("https_bind", network.https_bind ?? "443");
    set("worker_concurrency", defaults.worker_concurrency ?? 2);
  },

  update() {
    const url = value("public_url") ?? "";
    byId("public_url-hint").textContent = url.startsWith("http:") ? HTTP_HINT : HTTPS_HINT;
    byId("network-summary").textContent =
      `HTTP ${value("http_bind") ?? "–"}, HTTPS ${value("https_bind") ?? "–"}. ` +
      "Change them only if another program uses them.";
    const files = value("worker_concurrency") ?? "–";
    byId("worker-summary").textContent =
      `${files} ${files === "1" ? "file" : "files"} at the same time. ` +
      "A server with many cores can do more.";
  },

  answers() {
    return {
      instance_name: value("instance_name"),
      public_url: value("public_url"),
      network: compact({
        site_address: value("site_address"),
        http_bind: value("http_bind"),
        https_bind: value("https_bind"),
      }),
      worker_concurrency: value("worker_concurrency"),
    };
  },

  problems() {
    const files = Number(value("worker_concurrency"));
    const speed = Number.isInteger(files) && files >= 1 && files <= 32;
    return [
      ...required("instance_name", "Enter a name."),
      ...required("public_url", "Enter the address that people open."),
      ...wrongAddress("public_url", "Enter an address that starts with https:// or http://."),
      ...open([
        ...wrongPort("http_bind"),
        ...wrongPort("https_bind"),
        ...(speed ? [] : [problem(field("worker_concurrency"), "Enter a number from 1 to 32.")]),
      ]),
    ];
  },

  summary() {
    return [value("instance_name"), value("public_url")];
  },
};

export const storage = {
  id: "storage",
  title: "Storage",
  errors: ["storage"],
  tests: ["storage"],

  fill({ defaults, stored }) {
    const current = defaults.storage ?? {};
    this.bucket = current.type === "bundled" ? current.bucket : null;
    this.stored = stored;
    field("storage_type").value = current.type ?? "bundled";
    set("s3_endpoint", current.type === "s3" ? current.endpoint : "");
    set("s3_region", current.region ?? "us-east-1");
    set("s3_bucket", current.type === "s3" ? current.bucket : "");
    set("s3_path_style", current.path_style ?? true);
    this.external = current.type === "s3";
    storedHint("s3_access_key", this.external && stored.storage_access_key);
    storedHint("s3_secret_key", this.external && stored.storage_secret_key);
  },

  update() {
    visible("s3-fields", field("storage_type").value === "s3");
  },

  answers() {
    if (field("storage_type").value !== "s3") {
      return { storage: compact({ type: "bundled", bucket: this.bucket }) };
    }
    return {
      storage: compact({
        type: "s3",
        endpoint: value("s3_endpoint"),
        region: value("s3_region"),
        bucket: value("s3_bucket"),
        path_style: field("s3_path_style").checked,
        access_key: value("s3_access_key"),
        secret_key: value("s3_secret_key"),
      }),
    };
  },

  problems() {
    if (field("storage_type").value !== "s3") return [];
    const kept = (name) => this.external && this.stored[name];
    return [
      ...required("s3_endpoint", "Enter the address of the S3 service."),
      ...wrongAddress("s3_endpoint", "Enter an address that starts with https:// or http://."),
      ...required("s3_bucket", "Enter the name of the bucket."),
      ...required("s3_region", "Enter the region."),
      ...(kept("storage_access_key") ? [] : required("s3_access_key", "Enter the access key.")),
      ...(kept("storage_secret_key") ? [] : required("s3_secret_key", "Enter the secret key.")),
    ];
  },

  summary() {
    if (field("storage_type").value !== "s3") return ["Storage on this server"];
    return [`S3 bucket ${value("s3_bucket")} at ${value("s3_endpoint")}`];
  },
};
