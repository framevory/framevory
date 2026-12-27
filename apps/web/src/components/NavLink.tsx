import { Link, type LinkProps } from "@tanstack/react-router";
import type { ReactNode } from "react";

const NAV_LINK =
  "flex min-h-8.5 items-center gap-2.5 rounded-lg px-2.5 py-1 text-sm font-medium text-muted hover:bg-hover hover:text-ink aria-[current]:bg-hover aria-[current]:text-ink";

interface NavLinkProps extends Omit<LinkProps, "children"> {
  icon?: ReactNode;
  within?: boolean;
  onClick?: () => void;
  children: ReactNode;
}

/** Menu link that marks the current page; `within` also marks it for pages below it. */
export function NavLink({ icon, within = false, children, ...props }: NavLinkProps) {
  return (
    <Link
      {...props}
      className={NAV_LINK}
      inactiveProps={{ "aria-current": within ? "true" : undefined }}
    >
      {icon}
      {children}
    </Link>
  );
}
