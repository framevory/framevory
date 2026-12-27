import { ChevronDown, X } from "lucide-react";
import { type ReactNode, useEffect, useId, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import { formatDay } from "../lib/format";
import { Button, Field, Input } from "./ui";

const CHIP =
  "inline-flex h-8.5 items-center gap-1.5 rounded-lg border text-sm font-medium focus-within:outline-2 focus-within:outline-offset-2 focus-within:outline-focus";

/** Return the classes of a filter; a filter in use stands out. */
function chipClass(used: boolean): string {
  return `${CHIP} ${used ? "border-line-strong bg-hover text-ink" : "border-line text-body hover:bg-soft"}`;
}

interface Choice<T extends string> {
  value: T;
  label: string;
}

/** List of choices that looks like a filter. */
function ChipSelect({
  label,
  value,
  used,
  onChange,
  children,
}: {
  label: string;
  value: string;
  used: boolean;
  onChange: (value: string) => void;
  children: ReactNode;
}) {
  return (
    <span className={`relative ${chipClass(used)}`}>
      <select
        aria-label={label}
        value={value}
        className="h-full max-w-56 appearance-none truncate rounded-lg bg-transparent pl-3 pr-8 outline-none"
        onChange={(event) => {
          onChange(event.target.value);
        }}
      >
        {children}
      </select>
      <ChevronDown aria-hidden className="pointer-events-none absolute right-2.5 size-3.5" />
    </span>
  );
}

/** Filter with a list of choices; its first choice shows the name of the filter. */
export function ChoiceChip<T extends string>({
  label,
  value,
  choices,
  onChange,
}: {
  label: string;
  value: T | undefined;
  choices: readonly Choice<T>[];
  onChange: (value: T | undefined) => void;
}) {
  return (
    <ChipSelect
      label={label}
      value={value ?? ""}
      used={value !== undefined}
      onChange={(next) => {
        onChange(choices.find((choice) => choice.value === next)?.value);
      }}
    >
      <option value="" className="bg-raised">
        {label}
      </option>
      {choices.map((choice) => (
        <option key={choice.value} value={choice.value} className="bg-raised">
          {choice.label}
        </option>
      ))}
    </ChipSelect>
  );
}

/** Order of a list; one of the choices is always in use. */
export function SortChip<T extends string>({
  label,
  value,
  choices,
  onChange,
}: {
  label: string;
  value: T;
  choices: readonly Choice<T>[];
  onChange: (value: T) => void;
}) {
  return (
    <ChipSelect
      label={label}
      value={value}
      used={false}
      onChange={(next) => {
        onChange(choices.find((choice) => choice.value === next)?.value ?? value);
      }}
    >
      {choices.map((choice) => (
        <option key={choice.value} value={choice.value} className="bg-raised">
          {choice.label}
        </option>
      ))}
    </ChipSelect>
  );
}

/** Filter in use that one button removes. */
export function RemovableChip({
  label,
  note,
  onRemove,
}: {
  label: string;
  note?: string;
  onRemove: () => void;
}) {
  const { t } = useTranslation();
  return (
    <span className={`${chipClass(true)} pl-3 pr-1.5`}>
      <span>{label}</span>
      {note && <span className="font-normal text-muted">{note}</span>}
      <button
        type="button"
        className="rounded-md p-1 text-muted hover:text-ink"
        aria-label={t("search.removeFilter", { filter: label })}
        onClick={onRemove}
      >
        <X aria-hidden className="size-3.5" />
      </button>
    </span>
  );
}

type Translate = ReturnType<typeof useTranslation>["t"];

/** Return the text of a range of days, or nothing when it has no limit. */
export function daysLabel(
  from: string | null | undefined,
  to: string | null | undefined,
  t: Translate,
  locale: string,
): string | undefined {
  if (from && to) {
    const range = { from: formatDay(from, locale), to: formatDay(to, locale) };
    return t("search.captured.range", range);
  }
  if (from) return t("search.captured.since", { from: formatDay(from, locale) });
  if (to) return t("search.captured.until", { to: formatDay(to, locale) });
  return undefined;
}

interface Days {
  from?: string;
  to?: string;
}

/** Filter for the days when files were taken; the two days open in a small panel. */
export function DaysChip({ from, to, onChange }: Days & { onChange: (days: Days) => void }) {
  const { t, i18n } = useTranslation();
  const [open, setOpen] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const panel = useId();
  const label = daysLabel(from, to, t, i18n.language);

  useEffect(() => {
    if (!open) return;
    const onPointerDown = (event: PointerEvent) => {
      if (!(event.target instanceof Node) || !root.current?.contains(event.target)) setOpen(false);
    };
    document.addEventListener("pointerdown", onPointerDown);
    return () => {
      document.removeEventListener("pointerdown", onPointerDown);
    };
  }, [open]);

  return (
    <div
      ref={root}
      className="relative"
      onKeyDown={(event) => {
        if (event.key !== "Escape" || !open) return;
        event.stopPropagation();
        setOpen(false);
        button.current?.focus();
      }}
    >
      <button
        ref={button}
        type="button"
        aria-expanded={open}
        aria-controls={open ? panel : undefined}
        className={`${chipClass(label !== undefined)} pl-3 pr-2.5`}
        onClick={() => {
          setOpen(!open);
        }}
      >
        {label ?? t("search.capturedLabel")}
        <ChevronDown aria-hidden className="size-3.5" />
      </button>
      {open && (
        <div
          id={panel}
          role="group"
          aria-label={t("search.capturedLabel")}
          className="absolute left-0 top-full z-30 mt-1 w-60 space-y-3 rounded-xl border border-line bg-raised p-4 shadow-pop"
        >
          <Field label={t("search.from")}>
            {(id) => (
              <Input
                id={id}
                type="date"
                value={from ?? ""}
                max={to}
                onChange={(event) => {
                  onChange({ from: event.target.value || undefined, to });
                }}
              />
            )}
          </Field>
          <Field label={t("search.to")}>
            {(id) => (
              <Input
                id={id}
                type="date"
                value={to ?? ""}
                min={from}
                onChange={(event) => {
                  onChange({ from, to: event.target.value || undefined });
                }}
              />
            )}
          </Field>
          {label !== undefined && (
            <Button
              variant="secondary"
              onClick={() => {
                onChange({});
              }}
            >
              {t("search.anyDay")}
            </Button>
          )}
        </div>
      )}
    </div>
  );
}
