import type { ReactNode } from "react";

/** Titled part of the side panel of a file; a line separates it from the next one. */
export function PanelSection({
  title,
  actions,
  children,
}: {
  title: string;
  actions?: ReactNode;
  children: ReactNode;
}) {
  return (
    <section className="space-y-2.5 border-b border-line px-4 py-5 last:border-b-0 md:px-6">
      <div className="flex min-h-7 items-center justify-between gap-3">
        <h2 className="text-section text-ink">{title}</h2>
        {actions}
      </div>
      {children}
    </section>
  );
}
