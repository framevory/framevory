import { X } from "lucide-react";
import { type KeyboardEvent, type ReactNode, useEffect, useId, useRef } from "react";
import { createPortal } from "react-dom";
import { useTranslation } from "react-i18next";

const FOCUSABLE =
  'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

const PLACEMENTS = {
  center: "items-center justify-center p-4",
  left: "items-stretch justify-start",
  right: "items-stretch justify-end",
};

const PANELS = {
  md: "border bg-panel max-h-[90vh] w-full max-w-lg rounded-2xl",
  xl: "border bg-panel max-h-[95vh] w-full max-w-5xl rounded-2xl",
  drawer: "h-full w-72 max-w-[85vw] bg-ground",
  sheet: "h-full w-full bg-panel sm:max-w-sm sm:border-l",
};

const PLACEMENT_OF = {
  md: "center",
  xl: "center",
  drawer: "left",
  sheet: "right",
} as const;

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
      className={`fixed inset-0 z-50 flex bg-black/45 ${PLACEMENTS[PLACEMENT_OF[size]]}`}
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
        className={`flex flex-col overflow-y-auto border-line p-6 shadow-pop focus:outline-none ${PANELS[size]}`}
      >
        <div className="mb-4 flex items-start justify-between gap-4">
          <h2 id={titleId} className="min-w-0 truncate text-section text-ink">
            {title}
          </h2>
          <button
            type="button"
            aria-label={t("common.close")}
            onClick={() => {
              close.current();
            }}
            className="-m-1 rounded-lg p-1.5 text-muted hover:bg-hover hover:text-ink"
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
