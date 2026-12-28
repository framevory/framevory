import { useSyncExternalStore } from "react";

/** Return true while a media query matches; also true when the browser cannot tell. */
export function useMediaQuery(query: string): boolean {
  return useSyncExternalStore(
    (onChange) => {
      if (typeof globalThis.matchMedia !== "function") return () => undefined;
      const media = globalThis.matchMedia(query);
      media.addEventListener("change", onChange);
      return () => {
        media.removeEventListener("change", onChange);
      };
    },
    () =>
      typeof globalThis.matchMedia === "function" ? globalThis.matchMedia(query).matches : true,
  );
}
