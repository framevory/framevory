import type { ReactNode } from "react";

/** Class of a link in a row of tabs; the router marks the link of the open view. */
export const TAB =
  "-mb-px border-b-2 border-transparent pb-2.5 text-sm font-medium text-muted hover:text-ink aria-[current=page]:border-ink aria-[current=page]:text-ink";

/** Options that mark a tab only when also its search parameters agree. */
export const TAB_MATCH = { exact: true, includeSearch: true } as const;

/** Row of links that switch between the views of one page. */
export function Tabs({ label, children }: { label: string; children: ReactNode }) {
  return (
    <nav aria-label={label} className="flex gap-6 border-b border-line">
      {children}
    </nav>
  );
}
