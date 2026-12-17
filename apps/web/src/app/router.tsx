import {
  createRootRoute,
  createRoute,
  createRouter,
  Navigate,
  Outlet,
  type RouterHistory,
  useParams,
} from "@tanstack/react-router";
import type { ReactNode } from "react";

import { RequireInstanceAdmin, RequireSession } from "../components/AppShell";
import { AccountPage } from "../features/account/AccountPage";
import {
  AdminAuditPage,
  AdminOrganizationsPage,
  AdminUsersPage,
} from "../features/admin/AdminPages";
import { AdminHealthPage, AdminJobsPage } from "../features/admin/SystemPages";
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
import { assetSearch } from "../features/library/assets";
import { DuplicatesPage } from "../features/library/DuplicatesPage";
import { LibraryPage } from "../features/library/LibraryPage";
import { JobsPage } from "../features/org/JobsPage";
import { MembersPage } from "../features/org/MembersPage";
import { OrgAuditPage } from "../features/org/OrgAuditPage";
import { PoliciesPage } from "../features/org/PoliciesPage";
import { SourcesPage } from "../features/org/SourcesPage";
import { PeoplePage } from "../features/people/PeoplePage";
import { PersonPage } from "../features/people/PersonPage";
import { searchParams } from "../features/search/search";
import { SearchPage } from "../features/search/SearchPage";
import { SettingsPage } from "../features/settings/SettingsPage";
import { SharedPage } from "../features/sharing/SharedPage";
import { SharePage } from "../features/sharing/SharePage";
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

/** Wrap a page so that it needs a session and shows inside the app shell. */
function signedIn(Page: () => ReactNode) {
  return function SignedInPage() {
    return (
      <RequireSession>
        <Page />
      </RequireSession>
    );
  };
}

/** Wrap a page so that only instance admins see it. */
function instanceAdmin(Page: () => ReactNode) {
  return function InstanceAdminPage() {
    return (
      <RequireSession>
        <RequireInstanceAdmin>
          <Page />
        </RequireInstanceAdmin>
      </RequireSession>
    );
  };
}

/** Send the address of an organization to its home page. */
function OrgRedirect() {
  const { orgSlug } = useParams({ from: "/app/$orgSlug" });
  return <Navigate to="/app/$orgSlug/home" params={{ orgSlug }} replace />;
}

const rootRoute = createRootRoute({ component: Outlet });

/** Create a child of the root route. */
function page<P extends string>(path: P, component: () => ReactNode) {
  return createRoute({ getParentRoute: () => rootRoute, path, component });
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
  page("/app/$orgSlug", OrgRedirect),
  page("/app/$orgSlug/home", signedIn(HomePage)),
  page("/app/$orgSlug/library", signedIn(LibraryPage)),
  createRoute({
    getParentRoute: () => rootRoute,
    path: "/app/$orgSlug/assets/$assetId",
    validateSearch: assetSearch,
    component: signedIn(AssetPage),
  }),
  createRoute({
    getParentRoute: () => rootRoute,
    path: "/app/$orgSlug/search",
    validateSearch: searchParams,
    component: signedIn(SearchPage),
  }),
  page("/app/$orgSlug/collections", signedIn(CollectionsPage)),
  page("/app/$orgSlug/collections/$collectionId", signedIn(CollectionPage)),
  createRoute({
    getParentRoute: () => rootRoute,
    path: "/app/$orgSlug/events",
    validateSearch: eventsSearch,
    component: signedIn(EventsPage),
  }),
  page("/app/$orgSlug/events/$eventId", signedIn(EventPage)),
  page("/app/$orgSlug/favorites", signedIn(FavoritesPage)),
  page("/app/$orgSlug/people", signedIn(PeoplePage)),
  page("/app/$orgSlug/people/$personId", signedIn(PersonPage)),
  page("/app/$orgSlug/uploads", signedIn(UploadsPage)),
  page("/app/$orgSlug/shared", signedIn(SharedPage)),
  page("/app/$orgSlug/duplicates", signedIn(DuplicatesPage)),
  page("/org-admin/$orgSlug/members", signedIn(MembersPage)),
  createRoute({
    getParentRoute: () => rootRoute,
    path: "/org-admin/$orgSlug/sources",
    validateSearch: (search): SourcesSearch => ({
      connected: pickString(search.connected),
      connect_error: pickString(search.connect_error),
    }),
    component: signedIn(SourcesPage),
  }),
  page("/org-admin/$orgSlug/policies", signedIn(PoliciesPage)),
  page("/org-admin/$orgSlug/jobs", signedIn(JobsPage)),
  page("/org-admin/$orgSlug/ai", signedIn(OrgAiPage)),
  page("/org-admin/$orgSlug/usage", signedIn(UsagePage)),
  page("/org-admin/$orgSlug/export", signedIn(ExportPage)),
  page("/org-admin/$orgSlug/audit", signedIn(OrgAuditPage)),
  page("/settings", signedIn(SettingsPage)),
  createRoute({
    getParentRoute: () => rootRoute,
    path: "/settings/account",
    validateSearch: (search): AccountSearch => ({ linked: pickString(search.linked) }),
    component: signedIn(AccountPage),
  }),
  page("/admin/users", instanceAdmin(AdminUsersPage)),
  page("/admin/organizations", instanceAdmin(AdminOrganizationsPage)),
  page("/admin/providers", instanceAdmin(ProvidersPage)),
  page("/admin/health", instanceAdmin(AdminHealthPage)),
  page("/admin/jobs", instanceAdmin(AdminJobsPage)),
  page("/admin/audit", instanceAdmin(AdminAuditPage)),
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
}
