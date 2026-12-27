import { Images } from "lucide-react";
import type { ReactNode } from "react";

/** Grid of collection or event cards. */
export function AlbumGrid({
  label,
  columns = "grid-cols-2 md:grid-cols-3 2xl:grid-cols-4",
  children,
}: {
  label: string;
  columns?: string;
  children: ReactNode;
}) {
  return (
    <ul aria-label={label} className={`grid gap-x-4.5 gap-y-6 ${columns}`}>
      {children}
    </ul>
  );
}

/** Card with up to three cover pictures side by side, a title link and short facts. */
export function AlbumCard({
  covers,
  link,
  facts,
  badges,
  actions,
}: {
  covers: readonly string[];
  link: ReactNode;
  facts: ReactNode;
  badges?: ReactNode;
  actions?: ReactNode;
}) {
  return (
    <li className="group relative flex flex-col rounded-lg has-[a:focus-visible]:outline-2 has-[a:focus-visible]:outline-offset-4 has-[a:focus-visible]:outline-focus">
      <div className="flex aspect-[3/2] items-center justify-center gap-0.5 overflow-hidden rounded-xl bg-hover">
        {covers.map((cover) => (
          <img
            key={cover}
            src={cover}
            alt=""
            loading="lazy"
            decoding="async"
            className="h-full min-w-0 flex-1 object-cover"
          />
        ))}
        {covers.length === 0 && <Images aria-hidden className="size-7 text-muted" />}
      </div>
      <div className="flex flex-1 flex-col pt-2.5">
        <p className="truncate text-sm font-medium text-ink">{link}</p>
        <p className="text-xs text-muted">{facts}</p>
        {badges && <div className="mt-1.5 flex flex-wrap gap-1">{badges}</div>}
        {actions && <div className="relative z-10 mt-3 flex flex-wrap gap-2">{actions}</div>}
      </div>
    </li>
  );
}

/** Small label such as Restricted or a tag. */
export function Badge({ icon, children }: { icon?: ReactNode; children: ReactNode }) {
  return (
    <span className="inline-flex w-fit items-center gap-1 rounded-md bg-hover px-2 py-0.5 text-xs font-medium text-body">
      {icon}
      {children}
    </span>
  );
}

/** Class for a title link that makes the whole card clickable. */
export const CARD_LINK = "outline-none after:absolute after:inset-0 group-hover:underline";
