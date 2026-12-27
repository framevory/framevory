import { Connection, ModelPicker, VectorSize } from "./ai-fields.js";
import { byId, field, form, icon, make, problem, select, visible } from "./form.js";

const CARDS = ["anthropic", "openai", "gemini", "ollama"];
const TASKS = {
  vision: ["Image descriptions", "Describes each photo and video scene."],
  assistant: ["Assistant", "Answers questions and compares searches."],
  embedding: ["Search by meaning", "Finds files with a similar meaning."],
  transcription: ["Transcription", "Writes the speech of videos as text."],
};
const changed = () => form.dispatchEvent(new Event("change"));

function card(name, title, text) {
  const input = make("input", { type: "radio", name: "ai_provider", value: name });
  input.id = `ai_provider-${name}`;
  const words = make("span", {}, make("strong", {}, title), make("span", {}, text));
  return make("label", { class: "card" }, input, words);
}

function row(task, ...controls) {
  const [title, text] = TASKS[task];
  const words = make("div", { class: "row-text" }, make("strong", {}, title));
  words.append(make("span", {}, text));
  return make("li", {}, words, ...controls);
}

/** Keep the vector profile while the model of search stays the same. */
function sameModel(current, provider, model) {
  return current?.provider === provider && current.model === model && current.profile;
}

export const ai = {
  id: "ai",
  title: "AI",
  errors: ["ai"],
  tests: ["ai.vision", "ai.embedding", "ai.assistant", "ai.transcription"],

  fill({ defaults, stored, providers }) {
    this.providers = providers;
    this.stored = stored;
    this.current = defaults.ai ?? {};
    const { keep, provider, models = {} } = this.current;
    const cards = [];
    if (keep) cards.push(card("keep", "Current settings", "Keep the AI settings of this server"));
    for (const name of CARDS) {
      const { label, self_hosted: own } = this.find(name);
      cards.push(
        card(name, label.replace(/ \(.*/, ""), own ? "On your own server" : "Hosted service"),
      );
    }
    const others = providers.filter(({ name }) => !CARDS.includes(name));
    cards.push(card("other", "Other provider", "xAI, Mistral, OpenRouter and more"));
    cards.push(card("none", "No AI now", "Add it later in Settings"));
    byId("ai-cards").append(...cards);
    field("ai_other").append(...others.map(({ name, label }) => new Option(label, name)));
    const main = byId("ai-connection");
    this.main = new Connection("ai", main, false, (list) => this.offer(this.pickers, list));
    if (keep) this.choose("keep");
    else if (provider) this.choose(CARDS.includes(provider) ? provider : "other", provider);
    else if (defaults.public_url) this.choose("none");
    this.vectors = {
      ...this.current.search,
      ...(models.embedding && {
        provider,
        model: models.embedding,
        profile: models.embedding_profile,
      }),
    };
  },

  find(name) {
    return this.providers.find((item) => item.name === name);
  },

  choose(name, other = null) {
    byId(`ai_provider-${name}`).checked = true;
    if (name === "other") field("ai_other").value = other;
  },

  /** Return the name of the selected provider, or null without one. */
  selected() {
    const name = field("ai_provider").value;
    if (name === "other") return field("ai_other").value;
    return ["", "keep", "none"].includes(name) ? null : name;
  },

  offer(pickers, models) {
    for (const [task, picker] of Object.entries(pickers)) {
      picker.offer(models.filter(({ tasks }) => tasks.includes(task)));
    }
    this.update();
  },

  /** Make the fields and the task rows of the selected provider. */
  build(name) {
    this.built = name;
    this.pickers = {};
    this.second = null;
    this.size = null;
    byId("ai-model-rows").replaceChildren();
    if (!name) return;
    const provider = this.find(name);
    const same = this.current.provider === name;
    const models = same ? this.current.models : {};
    this.main.use(provider, same ? this.current : null, same && this.stored.ai_default);
    for (const task of Object.keys(TASKS)) {
      if (provider.tasks.includes(task)) this.addTask(task, models);
      else if (task === "embedding") this.addSecond(same ? this.current.search : null);
    }
  },

  addTask(task, models) {
    const measured = task === "embedding";
    const pick = measured ? () => this.size.measure() : null;
    const picker = new ModelPicker(`ai_model_${task}`, TASKS[task][0], pick);
    picker.value = models[task] ?? "";
    this.pickers[task] = picker;
    const item = row(task, picker.element);
    if (measured) {
      this.size = new VectorSize("ai_vector_size", this.main, picker);
      this.size.input.value = models.embedding_dimensions ?? "";
      item.append(this.size.element);
    }
    byId("ai-model-rows").append(item);
  },

  /** Offer a second provider for search, because the first one has no embedding models. */
  addSecond(current) {
    const add = make("button", { type: "button", class: "button" }, icon("plus"), "Add a model");
    const item = row("embedding", add);
    item.querySelector(".row-text > span").textContent = "Needs a second provider.";
    add.addEventListener("click", () => {
      this.openSecond(item, add, null);
      this.second.names.focus();
      changed();
    });
    byId("ai-model-rows").append(item);
    if (current) this.openSecond(item, add, current);
  },

  openSecond(item, add, current) {
    const [names, frame] = select({ id: "ai_search_provider" });
    const able = this.providers.filter(({ tasks }) => tasks.includes("embedding"));
    names.append(...able.map(({ name, label }) => new Option(label, name)));
    if (current) names.value = current.provider;
    const box = make("div", { class: "group" });
    const picker = new ModelPicker("ai_search_model", TASKS.embedding[0], () => size.measure());
    const connection = new Connection("ai_search", box, true, (list) =>
      this.offer({ embedding: picker }, list),
    );
    const size = new VectorSize("ai_search_vector_size", connection, picker);
    const use = (saved) => {
      const kept = saved && this.stored.ai_search;
      connection.use(this.find(names.value), saved, kept);
      picker.models = [];
      picker.value = saved?.model ?? "";
      size.input.value = saved?.dimensions ?? "";
    };
    names.addEventListener("change", () => use(names.value === current?.provider ? current : null));
    use(current);
    const remove = make("button", { type: "button", class: "button small" }, "Remove");
    const title = make("label", { for: picker.list.id }, "Model");
    const model = make("div", { class: "field" }, title, picker.element);
    const label = make("label", { for: names.id }, "Second provider");
    const panel = make(
      "div",
      { class: "group row-more" },
      make("div", { class: "field" }, label, frame),
      box,
      model,
      size.element,
      make("div", {}, remove),
    );
    remove.addEventListener("click", () => {
      panel.remove();
      add.hidden = false;
      this.second = null;
      add.focus();
      changed();
    });
    add.hidden = true;
    item.append(panel);
    this.second = { names, connection, picker, size };
  },

  update() {
    const kind = field("ai_provider").value;
    const name = this.selected();
    if (name !== this.built) this.build(name);
    visible("ai-other-field", kind === "other");
    visible("ai-connection", name);
    visible("ai-models", name);
    this.size?.update();
    this.second?.size.update();
    const note = byId("ai-note");
    const text = this.note(kind, name);
    note.hidden = !text;
    if (text && note.dataset.text !== text.join(" ")) {
      note.dataset.text = text.join(" ");
      const words = make("span", {}, make("strong", {}, text[0]), ` ${text[1]}`);
      note.replaceChildren(icon("info"), words);
    }
  },

  /** Return what search cannot do with the selected models. */
  note(kind, name) {
    if (kind === "none") {
      return ["Files get no AI descriptions.", "Search then finds only words in names."];
    }
    if (!name || this.pickers.embedding?.value || this.second) return null;
    const { label, tasks } = this.find(name);
    const start = tasks.includes("embedding")
      ? "No model for search by meaning is selected."
      : `${label} has no embedding model.`;
    if (!this.pickers.assistant.value) {
      return [start, "Without this model and the assistant, search finds only the same words."];
    }
    return [
      start,
      "Search then compares up to 30 files with the AI model. " +
        "For a large library, add a model for search by meaning.",
    ];
  },

  answers() {
    const name = this.selected();
    if (!name) return { ai: field("ai_provider").value === "keep" ? { keep: true } : {} };
    const answers = { ...this.main.answers(), models: {} };
    for (const [task, picker] of Object.entries(this.pickers)) {
      if (picker.value) answers.models[task] = picker.value;
    }
    if (answers.models.embedding) {
      answers.models.embedding_dimensions = this.size.input.value;
      const profile = sameModel(this.vectors, name, answers.models.embedding);
      if (profile) answers.models.embedding_profile = profile;
    }
    if (this.second) {
      const { connection, picker, size } = this.second;
      const provider = connection.answers();
      const profile = sameModel(this.vectors, provider.provider, picker.value);
      answers.search = { ...provider, model: picker.value, dimensions: size.input.value };
      if (profile) answers.search.profile = profile;
    }
    return { ai: answers };
  },

  problems() {
    const kind = field("ai_provider").value;
    if (!kind) {
      const text = "Select a provider, or select No AI now.";
      return [problem(byId("ai-cards").querySelector("input"), text)];
    }
    if (!this.selected()) return [];
    const found = this.main.problems();
    const pickers = Object.values(this.pickers);
    if (!pickers.some(({ value }) => value)) {
      const text = found.length ? "Then select a model." : "Select a model for one task or more.";
      found.push(problem(pickers[0].list, text, "No model is selected."));
    }
    if (this.pickers.embedding?.value) found.push(...this.size.problems());
    if (this.second) {
      const { connection, picker, size } = this.second;
      found.push(...connection.problems());
      if (picker.value) found.push(...size.problems());
      else found.push(problem(picker.list, "Select a model, or remove the second provider."));
    }
    return found;
  },

  summary() {
    const kind = field("ai_provider").value;
    if (kind === "keep") return ["The current AI settings stay."];
    const name = this.selected();
    if (!name) return ["No AI now"];
    const lines = [this.find(name).label];
    for (const [task, picker] of Object.entries(this.pickers)) {
      if (picker.value) lines.push(`${TASKS[task][0]}: ${picker.value}`);
    }
    if (this.second) {
      const { names, picker } = this.second;
      lines.push(`${TASKS.embedding[0]}: ${picker.value} of ${this.find(names.value).label}`);
    }
    return lines;
  },
};
