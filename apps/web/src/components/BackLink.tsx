import { ChevronLeft } from "lucide-react";
import type { ReactNode } from "react";

/** Class of the link above a page title that leads to the list the page belongs to. */
export const BACK_LINK =
  "mb-2 -ml-1 inline-flex items-center gap-1 text-sm text-muted hover:text-ink";

/** Arrow and text of a back link. */
export function BackLabel({ children }: { children: ReactNode }) {
  return (
    <>
      <ChevronLeft aria-hidden className="size-4" />
      {children}
    </>
  );
}
