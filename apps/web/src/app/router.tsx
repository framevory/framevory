import {
  createRootRoute,
  createRoute,
  createRouter,
  Outlet,
  type RouterHistory,
} from "@tanstack/react-router";

import { RequireInstanceAdmin, RequireSession } from "../components/AppShell";
import { AccountPage } from "../features/account/AccountPage";
import { OrgAiPage } from "../features/ai/OrgAiPage";
import { ProvidersPage } from "../features/ai/ProvidersPage";
import { UsagePage } from "../features/ai/UsagePage";
import {
  AdminAuditPage,
  AdminOrganizationsPage,
  AdminUsersPage,
} from "../features/admin/AdminPages";
import { InvitePage } from "../features/auth/InvitePage";
import { LoginPage } from "../features/auth/LoginPage";
import { ResetPasswordPage } from "../features/auth/ResetPasswordPage";
import { SetupPage } from "../features/auth/SetupPage";
import { AssetPage } from "../features/library/AssetPage";
import { DuplicatesPage } from "../features/library/DuplicatesPage";
import { LibraryPage } from "../features/library/LibraryPage";
import { MembersPage } from "../features/org/MembersPage";
import { OrgAuditPage } from "../features/org/OrgAuditPage";
import { SourcesPage } from "../features/org/SourcesPage";
import { searchParams } from "../features/search/search";
import { SearchPage } from "../features/search/SearchPage";
import { HomeRedirect } from "./HomeRedirect";

interface LoginSearch {
  redirect?: string;
  error?: string;
}

interface AccountSearch {
  linked?: string;
}

/** Keep only string values of a search object. */
function pickString(value: unknown): string | undefined {
  return typeof value === "string" ? value : undefined;
}

const rootRoute = createRootRoute({ component: Outlet });

const routes = [
  createRoute({ getParentRoute: () => rootRoute, path: "/", component: HomeRedirect }),
  createRoute({
    getParentRoute: () => rootRoute,
    path: "/login",
    component: LoginPage,
    validateSearch: (search): LoginSearch => ({
      redirect: pickString(search.redirect),
      error: pickString(search.error),
    }),
  }),
  createRoute({ getParentRoute: () => rootRoute, path: "/setup", component: SetupPage }),
  createRoute({ getParentRoute: () => rootRoute, path: "/invite", component: InvitePage }),
  createRoute({
    getParentRoute: () => rootRoute,
    path: "/reset-password",
    component: ResetPasswordPage,
  }),
  createRoute({
    getParentRoute: () => rootRoute,
    path: "/app/$orgSlug",
    component: () => (
      <RequireSession>
        <LibraryPage />
      </RequireSession>
    ),
  }),
  createRoute({
    getParentRoute: () => rootRoute,
    path: "/app/$orgSlug/assets/$assetId",
    component: () => (
      <RequireSession>
        <AssetPage />
      </RequireSession>
    ),
  }),
  createRoute({
    getParentRoute: () => rootRoute,
    path: "/app/$orgSlug/search",
    validateSearch: searchParams,
    component: () => (
      <RequireSession>
        <SearchPage />
      </RequireSession>
    ),
  }),
  createRoute({
    getParentRoute: () => rootRoute,
    path: "/app/$orgSlug/duplicates",
    component: () => (
      <RequireSession>
        <DuplicatesPage />
      </RequireSession>
    ),
  }),
  createRoute({
    getParentRoute: () => rootRoute,
    path: "/org-admin/$orgSlug/members",
    component: () => (
      <RequireSession>
        <MembersPage />
      </RequireSession>
    ),
  }),
  createRoute({
    getParentRoute: () => rootRoute,
    path: "/org-admin/$orgSlug/sources",
    component: () => (
      <RequireSession>
        <SourcesPage />
      </RequireSession>
    ),
  }),
  createRoute({
    getParentRoute: () => rootRoute,
    path: "/org-admin/$orgSlug/ai",
    component: () => (
      <RequireSession>
        <OrgAiPage />
      </RequireSession>
    ),
  }),
  createRoute({
    getParentRoute: () => rootRoute,
    path: "/org-admin/$orgSlug/usage",
    component: () => (
      <RequireSession>
        <UsagePage />
      </RequireSession>
    ),
  }),
  createRoute({
    getParentRoute: () => rootRoute,
    path: "/org-admin/$orgSlug/audit",
    component: () => (
      <RequireSession>
        <OrgAuditPage />
      </RequireSession>
    ),
  }),
  createRoute({
    getParentRoute: () => rootRoute,
    path: "/settings/account",
    validateSearch: (search): AccountSearch => ({ linked: pickString(search.linked) }),
    component: () => (
      <RequireSession>
        <AccountPage />
      </RequireSession>
    ),
  }),
  createRoute({
    getParentRoute: () => rootRoute,
    path: "/admin/users",
    component: () => (
      <RequireSession>
        <RequireInstanceAdmin>
          <AdminUsersPage />
        </RequireInstanceAdmin>
      </RequireSession>
    ),
  }),
  createRoute({
    getParentRoute: () => rootRoute,
    path: "/admin/organizations",
    component: () => (
      <RequireSession>
        <RequireInstanceAdmin>
          <AdminOrganizationsPage />
        </RequireInstanceAdmin>
      </RequireSession>
    ),
  }),
  createRoute({
    getParentRoute: () => rootRoute,
    path: "/admin/providers",
    component: () => (
      <RequireSession>
        <RequireInstanceAdmin>
          <ProvidersPage />
        </RequireInstanceAdmin>
      </RequireSession>
    ),
  }),
  createRoute({
    getParentRoute: () => rootRoute,
    path: "/admin/audit",
    component: () => (
      <RequireSession>
        <RequireInstanceAdmin>
          <AdminAuditPage />
        </RequireInstanceAdmin>
      </RequireSession>
    ),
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
}
