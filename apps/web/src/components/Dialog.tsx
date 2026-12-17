import { X } from "lucide-react";
import { type KeyboardEvent, type ReactNode, useEffect, useId, useRef } from "react";
import { createPortal } from "react-dom";
import { useTranslation } from "react-i18next";

const FOCUSABLE =
  'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

const PLACEMENTS = {
  center: "items-center justify-center p-4",
  left: "items-stretch justify-start",
};

const PANELS = {
  md: "max-h-[90vh] w-full max-w-lg rounded-lg",
  xl: "max-h-[95vh] w-full max-w-5xl rounded-lg",
  drawer: "h-full w-72 max-w-[85vw]",
};

interface DialogProps {
  title: string;
  onClose: () => void;
  children: ReactNode;
  size?: keyof typeof PANELS;
}

/** Return the elements of a panel that can take focus. */
function focusable(panel: HTMLElement): HTMLElement[] {
  return Array.from(panel.querySelectorAll<HTMLElement>(FOCUSABLE));
}

/** Modal dialog that keeps focus inside, closes on Escape and gives focus back on close. */
export function Dialog({ title, onClose, children, size = "md" }: DialogProps) {
  const { t } = useTranslation();
  const titleId = useId();
  const panel = useRef<HTMLDivElement>(null);
  const close = useRef(onClose);

  useEffect(() => {
    close.current = onClose;
  }, [onClose]);

  useEffect(() => {
    const opener = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const element = panel.current;
    if (element) {
      const autofocus = element.querySelector<HTMLElement>("[data-autofocus]");
      (autofocus ?? focusable(element)[1] ?? element).focus();
    }
    return () => {
      opener?.focus();
    };
  }, []);

  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.key === "Escape") {
      event.stopPropagation();
      close.current();
      return;
    }
    if (event.key !== "Tab" || !panel.current) return;
    const items = focusable(panel.current);
    const first = items[0];
    const last = items.at(-1);
    if (!first || !last) return;
    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      first.focus();
    }
  };

  return createPortal(
    <div
      className={`fixed inset-0 z-50 flex bg-black/50 ${size === "drawer" ? PLACEMENTS.left : PLACEMENTS.center}`}
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) close.current();
      }}
    >
      <div
        ref={panel}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
        onKeyDown={onKeyDown}
        className={`flex flex-col overflow-y-auto bg-white p-6 shadow-xl ring-1 ring-neutral-200 focus:outline-none dark:bg-neutral-900 dark:ring-neutral-800 ${PANELS[size]}`}
      >
        <div className="mb-4 flex items-start justify-between gap-4">
          <h2 id={titleId} className="min-w-0 truncate text-lg font-semibold">
            {title}
          </h2>
          <button
            type="button"
            aria-label={t("common.close")}
            onClick={() => {
              close.current();
            }}
            className="rounded-md p-1 text-neutral-500 hover:bg-neutral-100 focus-visible:outline-2 focus-visible:outline-indigo-600 dark:hover:bg-neutral-800"
          >
            <X aria-hidden className="size-5" />
          </button>
        </div>
        {children}
      </div>
    </div>,
    document.body,
  );
}
