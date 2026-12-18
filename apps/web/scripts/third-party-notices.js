/** Write dist/third-party-licenses.txt with the license files of the code in the web bundle. */
import { readFileSync, readdirSync, writeFileSync } from "node:fs";
import { join } from "node:path";

// Build tools that put their own code into the bundle: the Vite preload helper and Tailwind's base CSS.
const BUILD_TOOLS = ["vite", "tailwindcss"];
const NOTICE = /^(licen[cs]e|copying|copyright|notice|patents|unlicense)/i;
const RULE = "=".repeat(80);

const lock = JSON.parse(readFileSync("package-lock.json", "utf8"));
const packages = Object.entries(lock.packages)
  .filter(([path, entry]) => {
    const name = path.slice(path.lastIndexOf("node_modules/") + "node_modules/".length);
    return path && ((!entry.dev && !entry.devOptional) || BUILD_TOOLS.includes(name));
  })
  .map(([path, entry]) => ({
    path,
    name: path.slice(path.lastIndexOf("node_modules/") + "node_modules/".length),
    version: entry.version,
    license: entry.license ?? "UNKNOWN",
  }))
  .sort((a, b) => a.name.localeCompare(b.name) || a.version.localeCompare(b.version));

const lines = [
  "Third-party notices for the Framevory web app",
  "",
  "The web app contains code from the npm packages below. Their license files follow.",
  "Framevory itself is under the AGPL-3.0-only license.",
];
const seen = new Map();
for (const { path, name, version, license } of packages) {
  const owner = `${name} ${version}`;
  lines.push("", RULE, `${owner} (${license})`, RULE);
  const files = readdirSync(path)
    .filter((file) => NOTICE.test(file))
    .sort();
  if (files.length === 0) {
    lines.push("", "(No license file in the package; the license above applies.)");
  }
  for (const file of files) {
    const text = readFileSync(join(path, file), "utf8")
      .replace(/\r\n?/g, "\n")
      .split("\n")
      .map((line) => line.trimEnd())
      .join("\n")
      .replace(/^\n+|\n+$/g, "");
    const first = seen.get(text);
    if (first) {
      lines.push("", `--- ${file}: same text as ${first} ---`);
    } else {
      seen.set(text, `${owner} ${file}`);
      lines.push("", `--- ${file} ---`, text);
    }
  }
}
writeFileSync(join("dist", "third-party-licenses.txt"), `${lines.join("\n")}\n`);
