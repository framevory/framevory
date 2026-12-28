import { Check, CircleAlert, Info, LoaderCircle, TriangleAlert } from "lucide-react";
import type {
  ButtonHTMLAttributes,
  InputHTMLAttributes,
  ReactNode,
  Ref,
  SelectHTMLAttributes,
  TextareaHTMLAttributes,
} from "react";
import { forwardRef, useId, useState } from "react";

import { AboutLine } from "./AboutLine";
import { Logo } from "./Logo";

type Variant = "primary" | "secondary" | "danger" | "ghost";

const VARIANTS: Record<Variant, string> = {
  primary: "bg-solid text-on-solid hover:not-disabled:bg-solid-hover",
  secondary: "border border-line-strong bg-raised text-ink hover:not-disabled:bg-hover",
  danger: "bg-danger text-danger-ink hover:not-disabled:bg-danger-hover",
  ghost: "text-body hover:not-disabled:bg-hover hover:not-disabled:text-ink",
};

/** Return the classes of a button, also for links that look like one. */
export function buttonClass(variant: Variant = "primary"): string {
  return `inline-flex min-h-9 items-center justify-center gap-2 rounded-lg px-3.5 py-1.5 text-sm font-medium disabled:cursor-not-allowed disabled:opacity-55 motion-safe:transition-colors ${VARIANTS[variant]}`;
}

interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: Variant;
  busy?: boolean;
  ref?: Ref<HTMLButtonElement>;
}

/** Button with consistent styling and a busy state. */
export function Button({
  variant = "primary",
  busy = false,
  className = "",
  children,
  disabled,
  type = "button",
  ...props
}: ButtonProps) {
  return (
    <button
      type={type}
      disabled={disabled ?? busy}
      aria-busy={busy || undefined}
      className={`${buttonClass(variant)} ${className}`}
      {...props}
    >
      {busy && <LoaderCircle aria-hidden className="size-4 motion-safe:animate-spin" />}
      {children}
    </button>
  );
}

const FIELD_CLASS =
  "block min-h-9.5 w-full rounded-lg border border-line-strong bg-raised px-3 py-1.5 text-sm text-ink placeholder:text-muted aria-invalid:border-danger-ink disabled:bg-soft disabled:text-muted";

interface FieldProps {
  label: string;
  error?: string;
  hint?: ReactNode;
  children: (id: string, describedBy: string | undefined) => ReactNode;
}

/** Label, control and error message wired together for screen readers. */
export function Field({ label, error, hint, children }: FieldProps) {
  const id = useId();
  const messageId = `${id}-message`;
  const message = error ?? hint;
  return (
    <div className="space-y-1.5">
      <label htmlFor={id} className="block text-sm font-medium text-ink">
        {label}
      </label>
      {children(id, message ? messageId : undefined)}
      {message && (
        <p
          id={messageId}
          className={`text-xs wrap-anywhere ${error ? "font-medium text-danger-ink" : "text-muted"}`}
        >
          {message}
        </p>
      )}
    </div>
  );
}

/** Text input styled for forms. */
export const Input = forwardRef<HTMLInputElement, InputHTMLAttributes<HTMLInputElement>>(
  function Input({ className = "", ...props }, ref) {
    return <input ref={ref} className={`${FIELD_CLASS} ${className}`} {...props} />;
  },
);

/** Select styled for forms. */
export const Select = forwardRef<HTMLSelectElement, SelectHTMLAttributes<HTMLSelectElement>>(
  function Select({ className = "", ...props }, ref) {
    return <select ref={ref} className={`${FIELD_CLASS} ${className}`} {...props} />;
  },
);

/** Multi-line text input styled for forms. */
export const Textarea = forwardRef<
  HTMLTextAreaElement,
  TextareaHTMLAttributes<HTMLTextAreaElement>
>(function Textarea({ className = "", ...props }, ref) {
  return <textarea ref={ref} className={`${FIELD_CLASS} ${className}`} {...props} />;
});

/** Titled block of a page: the title and actions stand above a framed box. */
export function Card({
  title,
  hint,
  children,
  actions,
  flush = false,
}: {
  title?: string;
  hint?: ReactNode;
  children: ReactNode;
  actions?: ReactNode;
  flush?: boolean;
}) {
  return (
    <section className="space-y-3">
      {(title ?? actions) && (
        <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
          <div className="min-w-0">
            {title && <h2 className="text-section text-ink">{title}</h2>}
            {hint && <p className="mt-0.5 max-w-2xl text-sm text-pretty text-muted">{hint}</p>}
          </div>
          {actions}
        </div>
      )}
      <div className={`rounded-xl border border-line ${flush ? "" : "p-5"}`}>{children}</div>
    </section>
  );
}

const ALERTS = {
  error: { box: "bg-danger text-danger-ink", Icon: CircleAlert },
  success: { box: "bg-soft text-ink", Icon: Check },
  info: { box: "bg-info text-info-ink", Icon: Info },
  warning: { box: "bg-warning text-warning-ink", Icon: TriangleAlert },
};

/** Message box for errors, warnings and confirmations. */
export function Alert({
  tone = "error",
  children,
}: {
  tone?: keyof typeof ALERTS;
  children: ReactNode;
}) {
  const { box, Icon } = ALERTS[tone];
  return (
    <div
      role={tone === "error" ? "alert" : "status"}
      className={`flex items-start gap-2.5 rounded-xl px-4 py-3 text-sm ${box}`}
    >
      <Icon aria-hidden className="mt-0.5 size-4 shrink-0" />
      <div className="min-w-0 flex-1">{children}</div>
    </div>
  );
}

/** Centered note for a list without items. */
export function EmptyState({
  icon,
  title,
  children,
}: {
  icon: ReactNode;
  title: string;
  children?: ReactNode;
}) {
  return (
    <div className="flex flex-col items-center gap-3 px-4 py-16 text-center">
      <div className="flex size-14 items-center justify-center rounded-2xl bg-hover text-muted">
        {icon}
      </div>
      <h2 className="text-section text-ink">{title}</h2>
      {children && <div className="max-w-md text-sm text-muted">{children}</div>}
    </div>
  );
}

/** Centered loading indicator with an accessible label. */
export function Spinner({ label }: { label: string }) {
  return (
    <div role="status" className="flex items-center justify-center gap-2 p-8 text-sm text-muted">
      <LoaderCircle aria-hidden className="size-4 motion-safe:animate-spin" />
      <span>{label}</span>
    </div>
  );
}

/** Narrow centered page for sign-in style flows. */
export function AuthLayout({
  title,
  intro,
  children,
}: {
  title: string;
  intro?: ReactNode;
  children: ReactNode;
}) {
  return (
    <main className="flex min-h-screen items-center justify-center bg-ground p-4">
      <div className="w-full max-w-md space-y-6">
        <div className="rounded-2xl border border-line bg-panel p-6 sm:p-8">
          <Logo className="mb-5 size-9" />
          <h1 className="text-setup text-ink">{title}</h1>
          {intro && <p className="mt-1 text-sm text-muted">{intro}</p>}
          <div className="mt-6">{children}</div>
        </div>
        <AboutLine className="text-center" />
      </div>
    </main>
  );
}

/** Page heading with an optional introduction and actions. */
export function PageHeader({
  title,
  mark,
  intro,
  actions,
}: {
  title: string;
  mark?: ReactNode;
  intro?: ReactNode;
  actions?: ReactNode;
}) {
  return (
    <div className="mb-6 flex flex-wrap items-start justify-between gap-x-4 gap-y-3">
      <div className="min-w-0">
        <h1 className="text-title wrap-anywhere text-ink">
          {mark}
          {title}
        </h1>
        {intro && <p className="mt-1 max-w-2xl text-sm text-pretty text-muted">{intro}</p>}
      </div>
      {actions}
    </div>
  );
}

/** Read-only text with a copy button, for one-time links. */
export function CopyField({
  label,
  value,
  copyLabel,
  copiedLabel,
}: {
  label: string;
  value: string;
  copyLabel: string;
  copiedLabel: string;
}) {
  const id = useId();
  const [copied, setCopied] = useState(false);
  return (
    <div className="space-y-1.5">
      <label htmlFor={id} className="block text-sm font-medium text-ink">
        {label}
      </label>
      <div className="flex gap-2">
        <Input
          id={id}
          readOnly
          value={value}
          onFocus={(event) => {
            event.target.select();
          }}
        />
        <Button
          variant="secondary"
          onClick={() => {
            void navigator.clipboard.writeText(value).then(() => {
              setCopied(true);
            });
          }}
        >
          {copied ? copiedLabel : copyLabel}
        </Button>
      </div>
    </div>
  );
}
