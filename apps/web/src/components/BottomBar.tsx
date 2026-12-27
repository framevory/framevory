import { Link, type LinkProps } from "@tanstack/react-router";
import { CalendarDays, Folder, House, LayoutGrid, Menu } from "lucide-react";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";

import { useCurrentOrganization } from "../lib/currentOrganization";

const ITEM =
  "flex flex-1 flex-col items-center gap-1 rounded-lg px-1 py-2 text-[0.75rem] font-medium text-muted aria-[current]:text-ink";
const ICON = "size-5";

/** Link of the bottom bar with its icon above the name. */
function Item({
  icon,
  children,
  ...props
}: Omit<LinkProps, "children"> & { icon: ReactNode; children: ReactNode }) {
  return (
    <Link {...props} className={ITEM}>
      {icon}
      {children}
    </Link>
  );
}

/** The most used pages at the bottom of a small screen; "More" opens the full menu. */
export function BottomBar({ menuOpen, onMenu }: { menuOpen: boolean; onMenu: () => void }) {
  const { t } = useTranslation();
  const { organization } = useCurrentOrganization();
  const params = { orgSlug: organization?.slug ?? "" };
  return (
    <nav
      aria-label={t("nav.quick")}
      className="fixed inset-x-0 bottom-0 z-30 flex border-t border-line bg-panel px-2 pb-[env(safe-area-inset-bottom)] md:hidden"
    >
      {organization && (
        <>
          <Item
            to="/app/$orgSlug/home"
            params={params}
            icon={<House aria-hidden className={ICON} />}
          >
            {t("nav.home")}
          </Item>
          <Item
            to="/app/$orgSlug/library"
            params={params}
            icon={<LayoutGrid aria-hidden className={ICON} />}
          >
            {t("nav.library")}
          </Item>
          <Item
            to="/app/$orgSlug/collections"
            params={params}
            icon={<Folder aria-hidden className={ICON} />}
          >
            {t("nav.collections")}
          </Item>
          <Item
            to="/app/$orgSlug/events"
            params={params}
            icon={<CalendarDays aria-hidden className={ICON} />}
          >
            {t("nav.events")}
          </Item>
        </>
      )}
      <button type="button" aria-expanded={menuOpen} className={ITEM} onClick={onMenu}>
        <Menu aria-hidden className={ICON} />
        {t("nav.more")}
      </button>
    </nav>
  );
}
