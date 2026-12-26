import { Link, type LinkProps, useNavigate, useParams, useRouter } from "@tanstack/react-router";
import {
  Activity,
  Archive,
  BarChart3,
  Building2,
  CalendarDays,
  CloudUpload,
  Contact,
  Copy,
  Cpu,
  FolderTree,
  HeartPulse,
  House,
  Images,
  Library,
  ListChecks,
  LogOut,
  Menu,
  ScrollText,
  Search,
  Settings,
  Share2,
  ShieldCheck,
  SlidersHorizontal,
  Star,
  UserRound,
  Users,
} from "lucide-react";
import { type ReactNode, useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import { UploadBadge } from "../features/uploads/UploadBadge";
import { usePolicies } from "../lib/policies";
import { useOrganizations, useSession, useSignOut } from "../lib/session";
import { AboutLine } from "./AboutLine";
import { Dialog } from "./Dialog";
import { Alert, Button, Select, Spinner } from "./ui";

const NAV_LINK =
  "flex items-center gap-2 rounded-md px-3 py-2 text-sm font-medium text-neutral-700 hover:bg-neutral-100 focus-visible:outline-2 focus-visible:outline-indigo-600 dark:text-neutral-200 dark:hover:bg-neutral-800";
const NAV_ACTIVE = "bg-neutral-100 text-neutral-900 dark:bg-neutral-800 dark:text-white";
const ICON = "size-4";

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

/** Small heading above a group of links. */
function NavHeading({ children }: { children: ReactNode }) {
  return (
    <p className="mt-4 truncate px-3 text-xs font-medium uppercase text-neutral-500">{children}</p>
  );
}

/** Organization switcher, navigation and account actions. */
function Navigation({ onNavigate }: { onNavigate?: () => void }) {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const signOut = useSignOut();
  const user = useSession().data;
  const organizations = useOrganizations();
  const { orgSlug } = useParams({ strict: false });
  const current =
    organizations.data?.find((item) => item.slug === orgSlug) ?? organizations.data?.[0];
  const policies = usePolicies(current?.id);
  const editor = current !== undefined && current.role !== "viewer";
  const admin = current?.role === "admin";
  const params = { orgSlug: current?.slug ?? "" };
  const link = { onClick: onNavigate };

  return (
    <div className="flex flex-1 flex-col gap-6">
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
            onChange={(event) => {
              onNavigate?.();
              void navigate({ to: "/app/$orgSlug/home", params: { orgSlug: event.target.value } });
            }}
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
              {...link}
              to="/app/$orgSlug/home"
              params={params}
              icon={<House aria-hidden className={ICON} />}
            >
              {t("nav.home")}
            </NavLink>
            <NavLink
              {...link}
              to="/app/$orgSlug/library"
              params={params}
              icon={<Library aria-hidden className={ICON} />}
            >
              {t("nav.library")}
            </NavLink>
            <NavLink
              {...link}
              to="/app/$orgSlug/search"
              params={params}
              icon={<Search aria-hidden className={ICON} />}
            >
              {t("nav.search")}
            </NavLink>
            <NavLink
              {...link}
              to="/app/$orgSlug/collections"
              params={params}
              icon={<Images aria-hidden className={ICON} />}
            >
              {t("nav.collections")}
            </NavLink>
            <NavLink
              {...link}
              to="/app/$orgSlug/events"
              params={params}
              icon={<CalendarDays aria-hidden className={ICON} />}
            >
              {t("nav.events")}
            </NavLink>
            <NavLink
              {...link}
              to="/app/$orgSlug/favorites"
              params={params}
              icon={<Star aria-hidden className={ICON} />}
            >
              {t("nav.favorites")}
            </NavLink>
            {policies.data?.people_tags_enabled && (
              <NavLink
                {...link}
                to="/app/$orgSlug/people"
                params={params}
                icon={<Contact aria-hidden className={ICON} />}
              >
                {t("nav.people")}
              </NavLink>
            )}
            <NavLink
              {...link}
              to="/app/$orgSlug/duplicates"
              params={params}
              icon={<Copy aria-hidden className={ICON} />}
            >
              {t("nav.duplicates")}
            </NavLink>
            {editor && (
              <>
                <NavLink
                  {...link}
                  to="/app/$orgSlug/uploads"
                  params={params}
                  icon={<CloudUpload aria-hidden className={ICON} />}
                >
                  {t("nav.uploads")}
                  <UploadBadge orgId={current.id} />
                </NavLink>
                <NavLink
                  {...link}
                  to="/app/$orgSlug/shared"
                  params={params}
                  icon={<Share2 aria-hidden className={ICON} />}
                >
                  {t("nav.shared")}
                </NavLink>
              </>
            )}
            <NavHeading>{current.name}</NavHeading>
            <NavLink
              {...link}
              to="/org-admin/$orgSlug/members"
              params={params}
              icon={<Users aria-hidden className={ICON} />}
            >
              {t("nav.members")}
            </NavLink>
            {admin && (
              <>
                <NavLink
                  {...link}
                  to="/org-admin/$orgSlug/sources"
                  params={params}
                  icon={<FolderTree aria-hidden className={ICON} />}
                >
                  {t("nav.sources")}
                </NavLink>
                <NavLink
                  {...link}
                  to="/org-admin/$orgSlug/policies"
                  params={params}
                  icon={<SlidersHorizontal aria-hidden className={ICON} />}
                >
                  {t("nav.policies")}
                </NavLink>
                <NavLink
                  {...link}
                  to="/org-admin/$orgSlug/jobs"
                  params={params}
                  icon={<ListChecks aria-hidden className={ICON} />}
                >
                  {t("nav.jobs")}
                </NavLink>
                <NavLink
                  {...link}
                  to="/org-admin/$orgSlug/ai"
                  params={params}
                  icon={<Cpu aria-hidden className={ICON} />}
                >
                  {t("nav.ai")}
                </NavLink>
                <NavLink
                  {...link}
                  to="/org-admin/$orgSlug/usage"
                  params={params}
                  icon={<BarChart3 aria-hidden className={ICON} />}
                >
                  {t("nav.usage")}
                </NavLink>
                <NavLink
                  {...link}
                  to="/org-admin/$orgSlug/export"
                  params={params}
                  icon={<Archive aria-hidden className={ICON} />}
                >
                  {t("nav.export")}
                </NavLink>
                <NavLink
                  {...link}
                  to="/org-admin/$orgSlug/audit"
                  params={params}
                  icon={<ScrollText aria-hidden className={ICON} />}
                >
                  {t("nav.orgAudit")}
                </NavLink>
              </>
            )}
          </>
        )}
        <NavHeading>{t("nav.you")}</NavHeading>
        <NavLink {...link} to="/settings/account" icon={<UserRound aria-hidden className={ICON} />}>
          {t("nav.account")}
        </NavLink>
        <NavLink
          {...link}
          to="/settings"
          activeOptions={{ exact: true }}
          icon={<Settings aria-hidden className={ICON} />}
        >
          {t("nav.settings")}
        </NavLink>
        {user?.is_instance_admin && (
          <>
            <NavHeading>{t("nav.instance")}</NavHeading>
            <NavLink
              {...link}
              to="/admin/users"
              icon={<ShieldCheck aria-hidden className={ICON} />}
            >
              {t("nav.users")}
            </NavLink>
            <NavLink
              {...link}
              to="/admin/organizations"
              icon={<Building2 aria-hidden className={ICON} />}
            >
              {t("nav.organizations")}
            </NavLink>
            <NavLink {...link} to="/admin/providers" icon={<Cpu aria-hidden className={ICON} />}>
              {t("nav.providers")}
            </NavLink>
            <NavLink
              {...link}
              to="/admin/health"
              icon={<HeartPulse aria-hidden className={ICON} />}
            >
              {t("nav.health")}
            </NavLink>
            <NavLink {...link} to="/admin/jobs" icon={<Activity aria-hidden className={ICON} />}>
              {t("nav.instanceJobs")}
            </NavLink>
            <NavLink {...link} to="/admin/audit" icon={<ScrollText aria-hidden className={ICON} />}>
              {t("nav.instanceAudit")}
            </NavLink>
          </>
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
          <LogOut aria-hidden className={ICON} />
          {t("nav.signOut")}
        </Button>
        <AboutLine className="px-3" />
      </div>
    </div>
  );
}

/** Notice that the organization of the current page is suspended. */
function SuspendedNotice() {
  const { t } = useTranslation();
  const { orgSlug } = useParams({ strict: false });
  const organization = useOrganizations().data?.find((item) => item.slug === orgSlug);
  if (!organization?.suspended) return null;
  return (
    <div className="mb-6">
      <Alert tone="info">{t("nav.suspended", { organization: organization.name })}</Alert>
    </div>
  );
}

/** Layout for signed-in pages: skip link, sidebar, mobile menu and the page. */
export function AppShell({ children }: { children: ReactNode }) {
  const { t } = useTranslation();
  const [menuOpen, setMenuOpen] = useState(false);
  const main = useRef<HTMLElement>(null);

  return (
    <div className="flex min-h-screen bg-neutral-50 text-neutral-900 dark:bg-neutral-950 dark:text-neutral-100">
      <a
        href="#main-content"
        onClick={(event) => {
          event.preventDefault();
          main.current?.focus();
        }}
        className="sr-only z-50 rounded-md bg-white px-4 py-2 text-sm font-semibold text-indigo-700 shadow focus:not-sr-only focus:fixed focus:left-4 focus:top-4 dark:bg-neutral-900 dark:text-indigo-300"
      >
        {t("nav.skip")}
      </a>
      <aside className="sticky top-0 hidden h-screen w-64 shrink-0 flex-col gap-6 overflow-y-auto border-r border-neutral-200 bg-white p-4 md:flex dark:border-neutral-800 dark:bg-neutral-900">
        <Link to="/" className="px-3 text-lg font-semibold tracking-tight">
          {t("app.name")}
        </Link>
        <Navigation />
      </aside>
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex items-center justify-between gap-4 border-b border-neutral-200 bg-white px-4 py-3 md:hidden dark:border-neutral-800 dark:bg-neutral-900">
          <Link to="/" className="text-lg font-semibold tracking-tight">
            {t("app.name")}
          </Link>
          <Button
            variant="ghost"
            aria-expanded={menuOpen}
            onClick={() => {
              setMenuOpen(true);
            }}
          >
            <Menu aria-hidden className="size-5" />
            {t("nav.menu")}
          </Button>
        </header>
        {menuOpen && (
          <Dialog
            title={t("app.name")}
            size="drawer"
            onClose={() => {
              setMenuOpen(false);
            }}
          >
            <Navigation
              onNavigate={() => {
                setMenuOpen(false);
              }}
            />
          </Dialog>
        )}
        <main
          id="main-content"
          ref={main}
          tabIndex={-1}
          className="min-w-0 flex-1 p-4 focus:outline-none sm:p-6 md:p-10"
        >
          <SuspendedNotice />
          {children}
        </main>
      </div>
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
