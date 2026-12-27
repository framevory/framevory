import { Check, Info, LoaderCircle, type LucideIcon, TriangleAlert } from "lucide-react";
import type { ReactNode } from "react";

export type StateTone = "ok" | "off" | "busy" | "info" | "warning" | "danger";

const TONES: Record<StateTone, string> = {
  ok: "text-muted",
  off: "text-muted",
  busy: "bg-info px-2 py-0.5 text-info-ink",
  info: "bg-info px-2 py-0.5 text-info-ink",
  warning: "bg-warning px-2 py-0.5 text-warning-ink",
  danger: "bg-danger px-2 py-0.5 text-danger-ink",
};

const ICONS = {
  ok: Check,
  off: undefined,
  busy: LoaderCircle,
  info: Info,
  warning: TriangleAlert,
  danger: TriangleAlert,
};

/** State in words with an icon; only work, a task and a failure have a color. */
export function State({
  tone,
  icon,
  children,
}: {
  tone: StateTone;
  icon?: LucideIcon;
  children: ReactNode;
}) {
  const Icon = icon ?? ICONS[tone];
  return (
    <span
      className={`inline-flex w-fit items-center gap-1.5 rounded-md text-xs font-medium ${TONES[tone]}`}
    >
      {Icon && (
        <Icon
          aria-hidden
          className={`size-3.5 shrink-0 ${tone === "busy" ? "motion-safe:animate-spin" : ""}`}
        />
      )}
      <span className="self-baseline">{children}</span>
    </span>
  );
}
