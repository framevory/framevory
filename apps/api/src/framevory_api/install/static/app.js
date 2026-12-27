import { ai } from "./ai.js";
import { backups } from "./backup.js";
import { address, storage } from "./basics.js";
import { folders } from "./folders.js";
import { byId, describe, form, icon, make, showProblems } from "./form.js";
import { errorsByStep, items, renderReview } from "./review.js";
import { MESSAGES, SetupError, call, forgetToken, readToken } from "./server.js";

const QUESTIONS = [address, storage, ai, folders, backups];
const REVIEW = { id: "review", title: "Review", problems: () => [] };
const STEPS = [...QUESTIONS, REVIEW];

const state = {
  step: address,
  visited: new Set(),
  shown: new Set(),
  reviewed: false,
  checked: null,
  checking: false,
  errors: {},
  results: [],
  notes: [],
};

const section = (step) => document.querySelector(`[data-step="${step.id}"]`);
const answers = () => Object.assign({}, ...QUESTIONS.map((step) => step.answers()));
const missing = () =>
  QUESTIONS.reduce(
    (sum, step) => sum + step.problems().length + (state.errors[step.id]?.length ?? 0),
    0,
  );

/** Replace the page with one message: an error or the end. */
function finish(title, text) {
  byId("wizard").hidden = true;
  byId("message").hidden = false;
  byId("message-title").textContent = title;
  byId("message-text").textContent = text;
  byId("message-title").focus();
}

function failed(error) {
  const code = error instanceof SetupError ? error.message : "unavailable";
  finish(...(MESSAGES[code] ?? MESSAGES.unavailable));
}

function stepState(step) {
  if (step === state.step) return "now";
  if (!state.visited.has(step)) return "todo";
  return step.problems().length || state.errors[step.id] ? "warn" : "done";
}

function renderSteps() {
  const list = STEPS.map((step, index) => {
    const kind = stepState(step);
    const mark = make("span", { class: "step-mark", "aria-hidden": "true" });
    if (kind === "done" || kind === "warn") mark.append(icon(kind === "done" ? "check" : "warn"));
    else mark.append(String(index + 1));
    const text = make("span", { class: "step-text" }, step.title);
    if (kind === "warn") text.append(make("small", {}, "Needs an answer"));
    if (kind === "done") text.append(make("span", { class: "sr-only" }, ", complete"));
    const button = make(
      "button",
      { type: "button", class: "step", "data-state": kind },
      mark,
      text,
    );
    if (step === state.step) button.setAttribute("aria-current", "step");
    button.addEventListener("click", () => go(step));
    return make("li", {}, button);
  });
  byId("steps").replaceChildren(...list);
}

/** Show the button at the bottom and why it does not work now. */
function renderFoot() {
  const review = state.step === REVIEW;
  const count = review ? missing() : 0;
  const failures = state.results.filter(({ ok }) => !ok).length;
  let why = "";
  if (count) why = `Answer ${items(count)} to continue`;
  else if (state.checking) why = "Framevory checks your answers…";
  else if (failures) why = `${items(failures)} did not pass the test`;
  byId("why").textContent = review ? why : "";
  byId("why").classList.toggle("warn", Boolean(count || failures));
  const next = byId("next");
  next.textContent = review
    ? "Install Framevory"
    : state.reviewed
      ? "Go to the review"
      : "Continue";
  next.setAttribute("aria-disabled", String(review && (count > 0 || state.checking)));
  if (review) next.setAttribute("aria-describedby", "why");
  else next.removeAttribute("aria-describedby");
  byId("back").hidden = state.step === STEPS[0];
}

function reviewText() {
  const count = missing();
  if (count) {
    const verb = count === 1 ? "needs" : "need";
    return `${items(count)} ${verb} an answer before the installation starts.`;
  }
  if (state.checking) return "Framevory checks your answers and tests the connections.";
  if (state.results.some(({ ok }) => !ok)) {
    return "A test failed. Correct the answer, or install now and correct it later.";
  }
  return "Framevory checked your answers. The installation can start.";
}

function render() {
  for (const step of state.shown) showProblems(section(step), step.problems());
  if (state.step === REVIEW) {
    byId("review-text").textContent = reviewText();
    renderReview(QUESTIONS, { ...state, go });
  }
  renderSteps();
  renderFoot();
}

/** Open a step; the step that the person leaves shows its problems from then on. */
function go(step, input = null) {
  const left = state.step;
  state.visited.add(left);
  if (left !== step && left !== REVIEW) state.shown.add(left);
  state.step = step;
  state.visited.add(step);
  for (const item of STEPS) section(item).hidden = item !== step;
  if (step === REVIEW) {
    state.reviewed = true;
    for (const item of QUESTIONS) {
      state.visited.add(item);
      state.shown.add(item);
    }
  }
  render();
  window.scrollTo(0, 0);
  (input ?? byId(`${step.id}-title`)).focus();
  if (step === REVIEW && !missing()) check();
}

/** Test the answers on the server once; a change of an answer needs a new test. */
async function check() {
  const current = JSON.stringify(answers());
  if (state.checked === current) return;
  Object.assign(state, { checked: current, checking: true });
  render();
  try {
    const data = await call("/api/check", { answers: JSON.parse(current), test: true });
    if (state.checked !== current) return;
    Object.assign(state, {
      checking: false,
      results: data.results,
      notes: data.notes,
      errors: errorsByStep(QUESTIONS, data.errors),
    });
    render();
  } catch (error) {
    failed(error);
  }
}

async function install() {
  if (missing() || state.checking) {
    byId("review-rows").querySelector(".warn button")?.focus();
    return;
  }
  state.checking = true;
  render();
  try {
    const data = await call("/api/apply", { answers: answers() });
    if (!data.applied) {
      Object.assign(state, { checking: false, errors: errorsByStep(QUESTIONS, data.errors) });
      render();
      return;
    }
    forgetToken();
    finish(
      "Go back to the terminal",
      "Framevory saved your answers, and the installer continues in the terminal. " +
        "At the end of a first installation, it shows a link. Open that link to create the first account.",
    );
  } catch (error) {
    failed(error);
  }
}

/** Continue to the next step, or show what this step still needs. */
function next() {
  if (state.step === REVIEW) {
    install();
    return;
  }
  const [first] = state.step.problems();
  if (first) {
    state.shown.add(state.step);
    render();
    first.input.focus();
    return;
  }
  go(state.reviewed ? REVIEW : STEPS[STEPS.indexOf(state.step) + 1]);
}

function update() {
  for (const step of QUESTIONS) step.update();
}

function changed() {
  update();
  if (state.checked !== JSON.stringify(answers())) {
    Object.assign(state, { checked: null, checking: false, errors: {}, results: [], notes: [] });
  }
  render();
  if (state.step === REVIEW && !missing()) check();
}

async function start() {
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    next();
  });
  if (!readToken()) {
    finish(...MESSAGES.invalid_token);
    return;
  }
  let data;
  try {
    data = await call("/api/defaults");
  } catch (error) {
    failed(error);
    return;
  }
  for (const step of QUESTIONS) step.fill(data);
  update();
  if (data.defaults.public_url) for (const step of QUESTIONS) state.visited.add(step);
  for (const input of form.querySelectorAll("input[id], select[id]")) describe(input);
  const end = new Date(Date.now() + data.expires_in * 1000);
  byId("deadline").textContent = end.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  form.addEventListener("input", changed);
  form.addEventListener("change", changed);
  byId("back").addEventListener("click", () => go(STEPS[STEPS.indexOf(state.step) - 1]));
  byId("message").hidden = true;
  byId("wizard").hidden = false;
  go(address);
}

start();
