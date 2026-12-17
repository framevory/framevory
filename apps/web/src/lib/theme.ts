export type ThemeChoice = "system" | "light" | "dark";

export const THEMES: readonly ThemeChoice[] = ["system", "light", "dark"];

const STORAGE_KEY = "fv_theme";
const DARK_QUERY = "(prefers-color-scheme: dark)";

/** Return the media query of the system color scheme, when the browser has one. */
function darkQuery(): MediaQueryList | undefined {
  return typeof globalThis.matchMedia === "function"
    ? globalThis.matchMedia(DARK_QUERY)
    : undefined;
}

/** Return the saved theme choice; system when nothing is saved. */
export function readTheme(): ThemeChoice {
  const saved = localStorage.getItem(STORAGE_KEY);
  return saved === "light" || saved === "dark" ? saved : "system";
}

/** Show the page in the theme that a choice gives. */
export function applyTheme(choice: ThemeChoice): void {
  const dark = choice === "dark" || (choice === "system" && (darkQuery()?.matches ?? false));
  document.documentElement.classList.toggle("dark", dark);
}

/** Save a theme choice on this device and apply it. */
export function saveTheme(choice: ThemeChoice): void {
  if (choice === "system") localStorage.removeItem(STORAGE_KEY);
  else localStorage.setItem(STORAGE_KEY, choice);
  applyTheme(choice);
}

/** Apply the saved theme and follow changes of the system theme. */
export function startTheme(): void {
  applyTheme(readTheme());
  darkQuery()?.addEventListener("change", () => {
    applyTheme(readTheme());
  });
}
