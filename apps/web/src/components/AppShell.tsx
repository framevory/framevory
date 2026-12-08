import { Link, type LinkProps, useNavigate, useParams, useRouter } from "@tanstack/react-router";
import {
  BarChart3,
  Building2,
  Copy,
  Cpu,
  FolderTree,
  Home,
  LogOut,
  ScrollText,
  Search,
  Settings,
  ShieldCheck,
  Users,
} from "lucide-react";
import { type ReactNode, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import { useOrganizations, useSession, useSignOut } from "../lib/session";
import { Alert, Button, Select, Spinner } from "./ui";

const NAV_LINK =
  "flex items-center gap-2 rounded-md px-3 py-2 text-sm font-medium text-neutral-700 hover:bg-neutral-100 dark:text-neutral-200 dark:hover:bg-neutral-800";
const NAV_ACTIVE = "bg-neutral-100 text-neutral-900 dark:bg-neutral-800 dark:text-white";

/** Sidebar link that marks the current page. */
function NavLink({
  icon,
  children,
  ...props
}: Omit<LinkProps, "children"> & { icon: ReactNode; children: ReactNode }) {
  return (
    <Link
      {...props}
      className={NAV_LINK}
      activeProps={{ className: NAV_ACTIVE, "aria-current": "page" }}
    >
      {icon}
      {children}
    </Link>
  );
}

/** Layout for signed-in pages: organization switcher, navigation and account menu. */
export function AppShell({ children }: { children: ReactNode }) {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const signOut = useSignOut();
  const user = useSession().data;
  const organizations = useOrganizations();
  const { orgSlug } = useParams({ strict: false });
  const current =
    organizations.data?.find((item) => item.slug === orgSlug) ?? organizations.data?.[0];
  const icon = "size-4";

  return (
    <div className="flex min-h-screen bg-neutral-50 text-neutral-900 dark:bg-neutral-950 dark:text-neutral-100">
      <aside className="hidden w-64 shrink-0 flex-col gap-6 border-r border-neutral-200 bg-white p-4 md:flex dark:border-neutral-800 dark:bg-neutral-900">
        <Link to="/" className="px-3 text-lg font-semibold tracking-tight">
          {t("app.name")}
        </Link>
        {organizations.data && organizations.data.length > 0 && (
          <div className="space-y-1 px-1">
            <label
              htmlFor="org-switcher"
              className="px-2 text-xs font-medium uppercase text-neutral-500"
            >
              {t("nav.organization")}
            </label>
            <Select
              id="org-switcher"
              value={current?.slug}
              onChange={(event) =>
                void navigate({ to: "/app/$orgSlug", params: { orgSlug: event.target.value } })
              }
            >
              {organizations.data.map((item) => (
                <option key={item.id} value={item.slug}>
                  {item.name}
                </option>
              ))}
            </Select>
          </div>
        )}
        <nav aria-label={t("nav.main")} className="flex flex-1 flex-col gap-1">
          {current && (
            <>
              <NavLink
                to="/app/$orgSlug"
                params={{ orgSlug: current.slug }}
                activeOptions={{ exact: true }}
                icon={<Home aria-hidden className={icon} />}
              >
                {t("nav.library")}
              </NavLink>
              <NavLink
                to="/app/$orgSlug/search"
                params={{ orgSlug: current.slug }}
                icon={<Search aria-hidden className={icon} />}
              >
                {t("nav.search")}
              </NavLink>
              <NavLink
                to="/app/$orgSlug/duplicates"
                params={{ orgSlug: current.slug }}
                icon={<Copy aria-hidden className={icon} />}
              >
                {t("nav.duplicates")}
              </NavLink>
              <NavLink
                to="/org-admin/$orgSlug/members"
                params={{ orgSlug: current.slug }}
                icon={<Users aria-hidden className={icon} />}
              >
                {t("nav.members")}
              </NavLink>
              {current.role === "admin" && (
                <>
                  <NavLink
                    to="/org-admin/$orgSlug/sources"
                    params={{ orgSlug: current.slug }}
                    icon={<FolderTree aria-hidden className={icon} />}
                  >
                    {t("nav.sources")}
                  </NavLink>
                  <NavLink
                    to="/org-admin/$orgSlug/ai"
                    params={{ orgSlug: current.slug }}
                    icon={<Cpu aria-hidden className={icon} />}
                  >
                    {t("nav.ai")}
                  </NavLink>
                  <NavLink
                    to="/org-admin/$orgSlug/usage"
                    params={{ orgSlug: current.slug }}
                    icon={<BarChart3 aria-hidden className={icon} />}
                  >
                    {t("nav.usage")}
                  </NavLink>
                  <NavLink
                    to="/org-admin/$orgSlug/audit"
                    params={{ orgSlug: current.slug }}
                    icon={<ScrollText aria-hidden className={icon} />}
                  >
                    {t("nav.orgAudit")}
                  </NavLink>
                </>
              )}
            </>
          )}
          <NavLink to="/settings/account" icon={<Settings aria-hidden className={icon} />}>
            {t("nav.account")}
          </NavLink>
          {user?.is_instance_admin && (
            <div className="mt-4 space-y-1">
              <p className="px-3 text-xs font-medium uppercase text-neutral-500">
                {t("nav.instance")}
              </p>
              <NavLink to="/admin/users" icon={<ShieldCheck aria-hidden className={icon} />}>
                {t("nav.users")}
              </NavLink>
              <NavLink to="/admin/organizations" icon={<Building2 aria-hidden className={icon} />}>
                {t("nav.organizations")}
              </NavLink>
              <NavLink to="/admin/providers" icon={<Cpu aria-hidden className={icon} />}>
                {t("nav.providers")}
              </NavLink>
              <NavLink to="/admin/audit" icon={<ScrollText aria-hidden className={icon} />}>
                {t("nav.instanceAudit")}
              </NavLink>
            </div>
          )}
        </nav>
        <div className="space-y-2 border-t border-neutral-200 pt-4 dark:border-neutral-800">
          <p className="truncate px-3 text-sm font-medium">{user?.display_name}</p>
          <p className="truncate px-3 text-xs text-neutral-500">{user?.email}</p>
          <Button
            variant="ghost"
            className="w-full justify-start"
            onClick={() => void signOut().then(() => navigate({ to: "/login" }))}
          >
            <LogOut aria-hidden className={icon} />
            {t("nav.signOut")}
          </Button>
        </div>
      </aside>
      <main className="min-w-0 flex-1 p-6 md:p-10">{children}</main>
    </div>
  );
}

/** Go to sign-in once, remembering the page that was requested. */
function SignInRedirect() {
  const router = useRouter();
  const navigate = useNavigate();
  const [redirect] = useState(() => router.state.location.href);
  useEffect(() => {
    void navigate({ to: "/login", search: { redirect }, replace: true });
  }, [navigate, redirect]);
  return null;
}

/** Render children inside the app shell when signed in; otherwise go to sign-in. */
export function RequireSession({ children }: { children: ReactNode }) {
  const { t } = useTranslation();
  const session = useSession();
  if (session.isPending) return <Spinner label={t("common.loading")} />;
  if (session.isError) return <Alert>{t("errors.network")}</Alert>;
  if (!session.data) return <SignInRedirect />;
  return <AppShell>{children}</AppShell>;
}

/** Render children only for instance admins. */
export function RequireInstanceAdmin({ children }: { children: ReactNode }) {
  const { t } = useTranslation();
  const user = useSession().data;
  if (!user?.is_instance_admin) return <Alert>{t("errors.forbidden")}</Alert>;
  return <>{children}</>;
}
