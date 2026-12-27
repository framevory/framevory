import type { ReactNode } from "react";

/** List for a framed box without padding, with a line between the rows. */
export function Rows({ label, children }: { label?: string; children: ReactNode }) {
  return (
    <ul aria-label={label} className="divide-y divide-line">
      {children}
    </ul>
  );
}

/** One row with an optional icon, a name with details, and states or actions at the right. */
export function Row({
  icon,
  title,
  detail,
  children,
  below,
}: {
  icon?: ReactNode;
  title: ReactNode;
  detail?: ReactNode;
  children?: ReactNode;
  below?: ReactNode;
}) {
  return (
    <li className="px-4 py-3 text-sm">
      <div className="flex min-h-9 flex-wrap items-center gap-x-4 gap-y-2">
        {icon && (
          <span className="flex size-9 shrink-0 items-center justify-center rounded-lg bg-hover text-body">
            {icon}
          </span>
        )}
        <div className="min-w-40 flex-1">
          <div className="font-medium wrap-anywhere text-ink">{title}</div>
          {detail && <div className="text-muted wrap-anywhere">{detail}</div>}
        </div>
        {children && <div className="flex flex-wrap items-center gap-x-3 gap-y-2">{children}</div>}
      </div>
      {below}
    </li>
  );
}

/** Note in a framed box without padding, for a list without items or an error above it. */
export function RowNote({ children }: { children: ReactNode }) {
  return <div className="px-4 py-3 text-sm text-muted">{children}</div>;
}
