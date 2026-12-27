const SVG = "http://www.w3.org/2000/svg";

export const STORED = "Stored. Leave it empty to keep it";
export const form = document.getElementById("setup");

export function byId(id) {
  return document.getElementById(id);
}

export function field(name) {
  return form.elements.namedItem(name);
}

export function value(name) {
  const text = field(name).value.trim();
  return text === "" ? null : text;
}

export function set(name, current) {
  const element = field(name);
  if (element.type === "checkbox") element.checked = Boolean(current);
  else element.value = current ?? "";
}

export function visible(id, shown) {
  byId(id).hidden = !shown;
}

export function compact(values) {
  return Object.fromEntries(Object.entries(values).filter(([, item]) => item != null));
}

export function storedHint(name, stored) {
  field(name).placeholder = stored ? STORED : "";
}

/** Make an element; attributes with the value null are left out. */
export function make(tag, attributes = {}, ...children) {
  const element = document.createElement(tag);
  for (const [name, item] of Object.entries(attributes)) {
    if (name === "onclick") element.addEventListener("click", item);
    else if (item != null) element.setAttribute(name, item);
  }
  element.append(...children);
  return element;
}

export function icon(name) {
  const svg = document.createElementNS(SVG, "svg");
  const use = document.createElementNS(SVG, "use");
  svg.setAttribute("class", "icon");
  svg.setAttribute("aria-hidden", "true");
  use.setAttribute("href", `#i-${name}`);
  svg.append(use);
  return svg;
}

export function select(attributes) {
  const element = make("select", attributes);
  return [element, make("span", { class: "select" }, element, icon("down"))];
}

/** A missing or wrong answer; the review page shows the summary. */
export function problem(input, text, summary = text) {
  return { input, text, summary };
}

export function required(name, text) {
  return value(name) === null ? [problem(field(name), text)] : [];
}

/** Connect an input to its hint and, when there is one, to its error. */
export function describe(input, error = null) {
  const hint = byId(`${input.id}-hint`);
  const ids = [hint?.id, error?.id].filter(Boolean);
  if (ids.length) input.setAttribute("aria-describedby", ids.join(" "));
  else input.removeAttribute("aria-describedby");
}

/** Show each problem below its field and remove the earlier ones. */
export function showProblems(section, problems) {
  for (const line of section.querySelectorAll(".error[data-problem]")) line.remove();
  for (const input of section.querySelectorAll("[aria-invalid]")) {
    input.removeAttribute("aria-invalid");
    describe(input);
  }
  for (const { input, text } of problems) {
    if (!input) continue;
    const error = make("p", { class: "error", id: `${input.id}-error`, "data-problem": "" }, text);
    input.closest(".field, .row-control, fieldset").append(error);
    input.setAttribute("aria-invalid", "true");
    describe(input, error);
  }
}

export function isAddress(text) {
  try {
    return /^https?:$/.test(new URL(text).protocol);
  } catch {
    return false;
  }
}
