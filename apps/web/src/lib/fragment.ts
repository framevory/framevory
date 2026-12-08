/** Read a value from the URL fragment, where one-time tokens travel without reaching servers. */
export function readFragmentParam(name: string): string | undefined {
  const params = new URLSearchParams(globalThis.location.hash.replace(/^#/, ""));
  return params.get(name) ?? undefined;
}

/** Remove the fragment from the address bar so tokens do not stay in history. */
export function clearFragment(): void {
  const { pathname, search } = globalThis.location;
  globalThis.history.replaceState(globalThis.history.state, "", `${pathname}${search}`);
}

/** Turn a display name into a URL slug. */
export function slugify(value: string): string {
  return value
    .normalize("NFKD")
    .replace(/[̀-ͯ]/g, "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 63);
}
