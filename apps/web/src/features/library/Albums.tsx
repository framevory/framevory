import { Images } from "lucide-react";
import type { ReactNode } from "react";

/** Grid of collection or event cards. */
export function AlbumGrid({ label, children }: { label: string; children: ReactNode }) {
  return (
    <ul
      aria-label={label}
      className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3 2xl:grid-cols-4"
    >
      {children}
    </ul>
  );
}

/** Card with a cover picture, a title link and short facts. */
export function AlbumCard({
  coverUrl,
  link,
  facts,
  badges,
  actions,
}: {
  coverUrl: string | null;
  link: ReactNode;
  facts: ReactNode;
  badges?: ReactNode;
  actions?: ReactNode;
}) {
  return (
    <li className="relative flex flex-col overflow-hidden rounded-lg bg-white shadow-sm ring-1 ring-neutral-200 focus-within:ring-2 focus-within:ring-indigo-600 dark:bg-neutral-900 dark:ring-neutral-800">
      <div className="flex aspect-[3/2] items-center justify-center bg-neutral-100 dark:bg-neutral-800">
        {coverUrl ? (
          <img
            src={coverUrl}
            alt=""
            loading="lazy"
            decoding="async"
            className="size-full object-cover"
          />
        ) : (
          <Images aria-hidden className="size-10 text-neutral-400" />
        )}
      </div>
      <div className="flex flex-1 flex-col gap-1 p-4">
        <h3 className="truncate font-semibold">{link}</h3>
        <p className="text-sm text-neutral-600 dark:text-neutral-300">{facts}</p>
        {badges && <div className="flex flex-wrap gap-1">{badges}</div>}
        {actions && <div className="relative z-10 mt-2 flex flex-wrap gap-2">{actions}</div>}
      </div>
    </li>
  );
}

/** Small label such as Restricted or Suggested. */
export function Badge({ icon, children }: { icon?: ReactNode; children: ReactNode }) {
  return (
    <span className="inline-flex items-center gap-1 rounded-full bg-neutral-100 px-2 py-0.5 text-xs font-medium text-neutral-700 dark:bg-neutral-800 dark:text-neutral-200">
      {icon}
      {children}
    </span>
  );
}

/** Class for a title link that makes the whole card clickable. */
export const CARD_LINK = "after:absolute after:inset-0 hover:underline focus-visible:outline-none";
