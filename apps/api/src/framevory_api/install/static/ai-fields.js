import { STORED, form, isAddress, make, problem, select } from "./form.js";
import { call, reason } from "./server.js";

const TYPE_ID = "::type";
const SKIPPED = "checks_skipped";

/** Ask the setup server; a failed call has an error code like a failed test. */
async function ask(path, body) {
  try {
    return await call(path, body);
  } catch (error) {
    return { error_code: error.message };
  }
}

/** The address and the key of one provider, with a button that reads its models. */
export class Connection {
  constructor(prefix, box, search, onModels) {
    Object.assign(this, { prefix, box, search, onModels, provider: null, request: 0 });
  }

  /** Show the fields that a provider needs; the earlier answers fill them again. */
  use(provider, current, stored) {
    this.provider = provider;
    this.kept = Boolean(stored);
    this.request += 1;
    this.status = make("p", { class: "hint", role: "status" });
    const fixed = provider.default_base_url && !current?.base_url;
    this.address = make("input", {
      id: `${this.prefix}_base_url`,
      type: "url",
      autocomplete: "off",
      placeholder: provider.name === "ollama" ? "http://192.168.1.20:11434" : null,
    });
    this.address.value = current?.base_url ?? provider.default_base_url ?? "";
    this.key = make("input", {
      id: `${this.prefix}_api_key`,
      type: "password",
      autocomplete: "off",
      placeholder: stored ? STORED : `Paste the key of your ${provider.label} account`,
    });
    this.button = make("button", { type: "button", class: "button", onclick: () => this.test() });
    this.button.textContent = provider.requires_key ? "Test the key" : "Test the address";
    const line = make("div", { class: "with-button" });
    if (!fixed) line.append(this.labelled(this.address, `Address of ${provider.label}`));
    if (provider.requires_key) line.append(this.labelled(this.key, "API key"));
    line.append(this.button);
    this.box.replaceChildren(make("div", { class: "field" }, line, this.status));
    for (const input of [this.address, this.key]) {
      input.addEventListener("keydown", (event) => {
        if (event.key !== "Enter") return;
        event.preventDefault();
        this.test();
      });
      input.addEventListener("input", () => this.say(""));
    }
  }

  labelled(input, text) {
    return make("div", { class: "field" }, make("label", { for: input.id }, text), input);
  }

  say(text, kind = "hint") {
    this.status.className = kind;
    this.status.textContent = text;
  }

  answers() {
    const { name, default_base_url: fixed, requires_key: needsKey } = this.provider;
    const answers = { provider: name };
    const address = this.address.value.trim();
    if (address && address !== fixed) answers.base_url = address;
    if (needsKey && this.key.value.trim()) answers.api_key = this.key.value.trim();
    return answers;
  }

  problems() {
    const found = [];
    const { label, requires_key: needsKey } = this.provider;
    if (!isAddress(this.address.value.trim())) {
      found.push(problem(this.address, `Enter the address of ${label}.`));
    }
    if (needsKey && !this.kept && !this.key.value.trim()) {
      found.push(problem(this.key, `Enter the API key of ${label}.`));
    }
    return found;
  }

  /** Read the models of the provider, which also shows if the key works. */
  async test() {
    const missing = this.problems()[0];
    if (missing) {
      this.say(missing.text, "error");
      missing.input.focus();
      return;
    }
    this.request += 1;
    const { request } = this;
    this.say("Framevory reads the models of the provider…");
    this.button.disabled = true;
    const data = await ask("/api/models", { provider: this.answers(), search: this.search });
    this.button.disabled = false;
    if (request !== this.request) return;
    this.onModels(data.models ?? []);
    const count = data.models?.length;
    if (data.error_code === SKIPPED) this.say("Tests are off. Type the model IDs.");
    else if (data.error_code) this.say(reason(data.error_code), "error");
    else this.say(`The connection works. The provider lists ${count} models.`, "good");
  }
}

/** The model of one task: from the list of the provider or a typed ID. */
export class ModelPicker {
  constructor(id, label, onPick) {
    const attributes = { id, "aria-label": `Model for ${label}` };
    const [list, frame] = select(attributes);
    this.input = make("input", { autocomplete: "off", "aria-label": `Model ID for ${label}` });
    this.input.id = `${id}-typed`;
    this.input.placeholder = "Model ID";
    this.input.hidden = true;
    this.element = make("div", { class: "row-control" }, frame, this.input);
    Object.assign(this, { list, onPick, models: [] });
    list.addEventListener("change", () => {
      this.input.hidden = list.value !== TYPE_ID;
      if (this.input.hidden) this.onPick?.();
      else this.input.focus();
    });
    this.input.addEventListener("change", () => this.onPick?.());
    this.offer([]);
  }

  get value() {
    return this.list.value === TYPE_ID ? this.input.value.trim() : this.list.value;
  }

  set value(model) {
    this.offer(this.models, model);
  }

  offer(models, current = this.value) {
    this.models = models;
    const typing = this.list.value === TYPE_ID;
    const known = models.some(({ id }) => id === current);
    const options = models.map(({ id, name }) => new Option(name ?? id, id));
    if (current && !known && !typing) options.unshift(new Option(current, current));
    this.list.replaceChildren(
      new Option("Select a model", ""),
      ...options,
      new Option("Type a model ID…", TYPE_ID),
    );
    this.list.value = typing && !known ? TYPE_ID : (current ?? "");
    this.input.hidden = this.list.value !== TYPE_ID;
  }
}

/** The number of values in a vector, which Framevory reads from the model. */
export class VectorSize {
  constructor(id, connection, picker) {
    const hint = `${id}-hint`;
    this.input = make("input", { id, type: "number", min: "8", "aria-describedby": hint });
    this.input.max = "8192";
    this.hint = make("p", { class: "hint", id: hint, role: "status" });
    const label = make("label", { for: id }, "Vector size");
    this.element = make("div", { class: "field row-more" }, label, this.input, this.hint);
    Object.assign(this, { connection, picker, request: 0 });
  }

  update() {
    this.element.hidden = !this.picker.value;
  }

  async measure() {
    this.input.value = "";
    this.hint.textContent = "";
    this.request += 1;
    const { request } = this;
    const model = this.picker.value;
    if (!model || this.connection.problems().length) return;
    this.hint.textContent = "Framevory reads the size from the model…";
    const { search } = this.connection;
    const provider = this.connection.answers();
    const data = await ask("/api/vector-size", { provider, search, model });
    if (request !== this.request) return;
    if (data.dimensions) this.input.value = data.dimensions;
    this.hint.textContent = data.dimensions
      ? "Framevory read this value from the model."
      : "Enter the vector size from the documentation of the model.";
    form.dispatchEvent(new Event("change"));
  }

  problems() {
    const size = Number(this.input.value);
    if (Number.isInteger(size) && size >= 8 && size <= 8192) return [];
    return [problem(this.input, "Enter the vector size, a number from 8 to 8192.")];
  }
}
