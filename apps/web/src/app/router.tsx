import {
  createRootRoute,
  createRoute,
  createRouter,
  Navigate,
  Outlet,
  type RouterHistory,
  useMatches,
  useParams,
} from "@tanstack/react-router";
import type { ReactNode } from "react";

import { type PageLayout, RequireInstanceAdmin, RequireSession } from "../components/AppShell";
import { AccountPage } from "../features/account/AccountPage";
import {
  ActivityPage,
  activitySearch,
  AdminActivityPage,
} from "../features/activity/ActivityPages";
import { AdminOrganizationsPage, AdminUsersPage } from "../features/admin/AdminPages";
import { AdminHealthPage } from "../features/admin/SystemPages";
import { OrgAiPage } from "../features/ai/OrgAiPage";
import { ProvidersPage } from "../features/ai/ProvidersPage";
import { UsagePage } from "../features/ai/UsagePage";
import { ExportPage } from "../features/exports/ExportPage";
import { InvitePage } from "../features/auth/InvitePage";
import { LoginPage } from "../features/auth/LoginPage";
import { ResetPasswordPage } from "../features/auth/ResetPasswordPage";
import { SetupPage } from "../features/auth/SetupPage";
import { CollectionPage } from "../features/collections/CollectionPage";
import { CollectionsPage } from "../features/collections/CollectionsPage";
import { EventPage } from "../features/events/EventPage";
import { EventsPage, eventsSearch } from "../features/events/EventsPage";
import { FavoritesPage } from "../features/favorites/FavoritesPage";
import { HomePage } from "../features/home/HomePage";
import { AssetPage } from "../features/library/AssetPage";
import { DuplicatesPage } from "../features/library/DuplicatesPage";
import { LibraryPage } from "../features/library/LibraryPage";
import { fileParams, libraryParams } from "../features/library/listing";
import { MembersPage } from "../features/org/MembersPage";
import { PoliciesPage } from "../features/org/PoliciesPage";
import { SourcesPage } from "../features/org/SourcesPage";
import { PeoplePage } from "../features/people/PeoplePage";
import { PersonPage } from "../features/people/PersonPage";
import { searchParams } from "../features/search/search";
import { SearchPage } from "../features/search/SearchPage";
import { SettingsPage } from "../features/settings/SettingsPage";
import { SharedPage } from "../features/sharing/SharedPage";
import { SharePage } from "../features/sharing/SharePage";
import { UpdatesPage } from "../features/updates/UpdatesPage";
import { UpgradePage } from "../features/updates/UpgradePage";
import { UploadsPage } from "../features/uploads/UploadsPage";
import { HomeRedirect } from "./HomeRedirect";

interface LoginSearch {
  redirect?: string;
  error?: string;
}

interface AccountSearch {
  linked?: string;
}

interface SourcesSearch {
  connected?: string;
  connect_error?: string;
}

/** Keep only string values of a search object. */
function pickString(value: unknown): string | undefined {
  return typeof value === "string" ? value : undefined;
}

type Audience = "member" | "instanceAdmin";

/** Keep one app shell for all signed-in pages, so that a page change does not reset the sidebar. */
function Layout(): ReactNode {
  const audience = useMatches({ select: (matches) => matches.at(-1)?.staticData.audience });
  if (!audience) return <Outlet />;
  return (
    <RequireSession>
      {audience === "instanceAdmin" ? (
        <RequireInstanceAdmin>
          <Outlet />
        </RequireInstanceAdmin>
      ) : (
        <Outlet />
      )}
    </RequireSession>
  );
}

/** Send the address of an organization to its home page. */
function OrgRedirect() {
  const { orgSlug } = useParams({ from: "/app/$orgSlug" });
  return <Navigate to="/app/$orgSlug/home" params={{ orgSlug }} replace />;
}

const rootRoute = createRootRoute({ component: Layout });

/** Create a child of the root route; an audience puts the page inside the app shell. */
function page<P extends string>(
  path: P,
  component: () => ReactNode,
  audience?: Audience,
  layout?: PageLayout,
) {
  return createRoute({
    getParentRoute: () => rootRoute,
    path,
    component,
    staticData: { audience, layout },
  });
}

const routes = [
  page("/", HomeRedirect),
  createRoute({
    getParentRoute: () => rootRoute,
    path: "/login",
    component: LoginPage,
    validateSearch: (search): LoginSearch => ({
      redirect: pickString(search.redirect),
      error: pickString(search.error),
    }),
  }),
  page("/setup", SetupPage),
  page("/invite", InvitePage),
  page("/reset-password", ResetPasswordPage),
  page("/s", SharePage),
  page("/upgrade", UpgradePage),
  page("/app/$orgSlug", OrgRedirect),
  page("/app/$orgSlug/home", HomePage, "member"),
  createRoute({
    getParentRoute: () => rootRoute,
    path: "/app/$orgSlug/library",
    validateSearch: libraryParams,
    component: LibraryPage,
    staticData: { audience: "member" },
  }),
  createRoute({
    getParentRoute: () => rootRoute,
    path: "/app/$orgSlug/assets/$assetId",
    validateSearch: fileParams,
    component: AssetPage,
    staticData: { audience: "member", layout: "file" },
  }),
  createRoute({
    getParentRoute: () => rootRoute,
    path: "/app/$orgSlug/search",
    validateSearch: searchParams,
    component: SearchPage,
    staticData: { audience: "member", layout: "split" },
  }),
  page("/app/$orgSlug/collections", CollectionsPage, "member"),
  page("/app/$orgSlug/collections/$collectionId", CollectionPage, "member"),
  createRoute({
    getParentRoute: () => rootRoute,
    path: "/app/$orgSlug/events",
    validateSearch: eventsSearch,
    component: EventsPage,
    staticData: { audience: "member" },
  }),
  page("/app/$orgSlug/events/$eventId", EventPage, "member"),
  page("/app/$orgSlug/favorites", FavoritesPage, "member"),
  page("/app/$orgSlug/people", PeoplePage, "member"),
  page("/app/$orgSlug/people/$personId", PersonPage, "member"),
  page("/app/$orgSlug/uploads", UploadsPage, "member"),
  page("/app/$orgSlug/shared", SharedPage, "member"),
  page("/app/$orgSlug/duplicates", DuplicatesPage, "member"),
  page("/org-admin/$orgSlug/members", MembersPage, "member", "settings"),
  createRoute({
    getParentRoute: () => rootRoute,
    path: "/org-admin/$orgSlug/sources",
    validateSearch: (search): SourcesSearch => ({
      connected: pickString(search.connected),
      connect_error: pickString(search.connect_error),
    }),
    component: SourcesPage,
    staticData: { audience: "member", layout: "settings" },
  }),
  page("/org-admin/$orgSlug/policies", PoliciesPage, "member", "settings"),
  page("/org-admin/$orgSlug/ai", OrgAiPage, "member", "settings"),
  page("/org-admin/$orgSlug/usage", UsagePage, "member", "settings"),
  page("/org-admin/$orgSlug/export", ExportPage, "member", "settings"),
  createRoute({
    getParentRoute: () => rootRoute,
    path: "/org-admin/$orgSlug/activity",
    validateSearch: activitySearch,
    component: ActivityPage,
    staticData: { audience: "member", layout: "settings" },
  }),
  page("/settings", SettingsPage, "member", "settings"),
  createRoute({
    getParentRoute: () => rootRoute,
    path: "/settings/account",
    validateSearch: (search): AccountSearch => ({ linked: pickString(search.linked) }),
    component: AccountPage,
    staticData: { audience: "member", layout: "settings" },
  }),
  page("/admin/users", AdminUsersPage, "instanceAdmin", "settings"),
  page("/admin/organizations", AdminOrganizationsPage, "instanceAdmin", "settings"),
  page("/admin/providers", ProvidersPage, "instanceAdmin", "settings"),
  page("/admin/health", AdminHealthPage, "instanceAdmin", "settings"),
  page("/admin/updates", UpdatesPage, "instanceAdmin", "settings"),
  createRoute({
    getParentRoute: () => rootRoute,
    path: "/admin/activity",
    validateSearch: activitySearch,
    component: AdminActivityPage,
    staticData: { audience: "instanceAdmin", layout: "settings" },
  }),
] as const;

const routeTree = rootRoute.addChildren(routes);

/** Create the application router, optionally with a custom history for tests. */
export function createAppRouter(history?: RouterHistory) {
  return createRouter({ routeTree, history });
}

declare module "@tanstack/react-router" {
  interface Register {
    router: ReturnType<typeof createAppRouter>;
  }
  interface StaticDataRouteOption {
    audience?: Audience;
    layout?: PageLayout;
  }
}
