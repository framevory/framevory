import { byId, icon, make } from "./form.js";
import { reason } from "./server.js";

const TESTS = {
  storage: "Bucket",
  "ai.vision": "Image descriptions",
  "ai.embedding": "Search by meaning",
  "ai.assistant": "Assistant",
  "ai.transcription": "Transcription",
};

export function items(count) {
  return `${count} ${count === 1 ? "item" : "items"}`;
}

/** Sort the messages of the server by the step that asks for the answer. */
export function errorsByStep(steps, errors) {
  const sorted = {};
  for (const text of errors) {
    const place = text.startsWith("storage.local_roots") ? "local_folders" : text;
    const step = steps.find((item) => item.errors?.some((name) => place.startsWith(name)));
    const { id } = step ?? steps[0];
    sorted[id] = [...(sorted[id] ?? []), text];
  }
  return sorted;
}

function button(label, className, onclick, name = label) {
  return make("button", { type: "button", class: className, "aria-label": name, onclick }, label);
}

function lines(texts) {
  return texts.map((text) => make("div", {}, text));
}

/** Make the row of one step: its answers, or what is missing with a way to correct it. */
function row(step, { errors, results, go }) {
  const problems = step.problems();
  const missing = [...problems.map(({ summary }) => summary), ...(errors[step.id] ?? [])];
  const title = make("span", { class: "answer-title" }, step.title);
  if (missing.length) {
    const given = (problems.length && step.actions?.()) || [{ label: "Answer" }];
    const actions = given.map(({ label, run }) =>
      button(label, "button small", () => {
        if (!run) return go(step, problems[0]?.input);
        run();
        return byId("review-title").focus();
      }),
    );
    const text = make("div", { class: "answer-text" }, ...lines(missing));
    return make(
      "li",
      { class: "warn" },
      title,
      text,
      make("div", { class: "answer-actions" }, ...actions),
    );
  }
  const text = make("div", { class: "answer-text" }, ...lines(step.summary()));
  const tested = results.filter(({ name }) => step.tests?.includes(name));
  for (const { name, ok, error_code: code } of tested) {
    if (!ok) text.append(make("div", { class: "error" }, `${TESTS[name]}: ${reason(code)}`));
  }
  if (tested.length && tested.every(({ ok }) => ok)) {
    text.append(make("div", { class: "good" }, "The connection works."));
  }
  const change = button("Change", "link", () => go(step), `Change ${step.title}`);
  return make("li", {}, title, text, change);
}

/** Show all answers with their problems, and the notes of the server. */
export function renderReview(steps, state) {
  byId("review-rows").replaceChildren(...steps.map((step) => row(step, state)));
  byId("review-notes").replaceChildren(
    ...state.notes.map((note) =>
      make("p", { class: "note" }, icon("info"), make("span", {}, note)),
    ),
  );
}
