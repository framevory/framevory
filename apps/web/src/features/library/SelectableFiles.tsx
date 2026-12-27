import { X } from "lucide-react";
import { type ReactNode, useEffect, useMemo, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import type { Organization } from "../../lib/session";
import type { Asset } from "./assets";
import { idsBetween, MAX_SELECTED, type Selection, SelectionContext } from "./selection";
import { BAR, BAR_BUTTON, type Removal, SelectionBar } from "./SelectionBar";

const NOTICE_MS = 6000;

/** List whose files can be selected; a bar at the bottom has the actions for them. */
export function SelectableFiles({
  organization,
  assets,
  removal,
  children,
}: {
  organization: Organization;
  assets: readonly Asset[];
  removal?: Removal;
  children: ReactNode;
}) {
  const { t } = useTranslation();
  const root = useRef<HTMLDivElement>(null);
  const [ids, setIds] = useState<ReadonlySet<string>>(new Set());
  const [anchor, setAnchor] = useState<string>();
  const [notice, setNotice] = useState<string>();
  const selected = useMemo(() => assets.filter((asset) => ids.has(asset.id)), [assets, ids]);
  const any = selected.length > 0;

  const finish = (message?: string) => {
    setIds(new Set());
    setNotice(message);
    root.current
      ?.querySelector<HTMLElement>('[data-grid-focus][tabindex="0"]')
      ?.focus({ preventScroll: true });
  };

  useEffect(() => {
    if (!any) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") setIds(new Set());
    };
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [any]);

  useEffect(() => {
    if (!notice) return;
    const timer = setTimeout(() => {
      setNotice(undefined);
    }, NOTICE_MS);
    return () => {
      clearTimeout(timer);
    };
  }, [notice]);

  const selection = useMemo<Selection>(() => {
    const present = selected.map((asset) => asset.id);
    return {
      count: present.length,
      has: (id) => ids.has(id),
      toggle: (id, range) => {
        const next = new Set(present);
        if (range && anchor) {
          const order = assets.map((asset) => asset.id);
          for (const item of idsBetween(order, anchor, id)) next.add(item);
        } else if (!next.delete(id)) next.add(id);
        setAnchor(id);
        setNotice(undefined);
        setIds(new Set([...next].slice(0, MAX_SELECTED)));
      },
    };
  }, [assets, selected, ids, anchor]);

  return (
    <SelectionContext value={selection}>
      <div ref={root}>
        {children}
        {any && (
          <SelectionBar
            organization={organization}
            assets={selected}
            removal={removal}
            onDone={finish}
          />
        )}
        <div role="status" className={notice ? BAR : undefined}>
          {notice && (
            <div className="pointer-events-auto flex items-center gap-2 rounded-xl bg-solid py-1.5 pl-4 pr-1.5 text-sm font-medium text-on-solid shadow-pop">
              {notice}
              <button
                type="button"
                aria-label={t("common.close")}
                className={BAR_BUTTON}
                onClick={() => {
                  finish();
                }}
              >
                <X aria-hidden className="size-4" />
              </button>
            </div>
          )}
        </div>
      </div>
    </SelectionContext>
  );
}
