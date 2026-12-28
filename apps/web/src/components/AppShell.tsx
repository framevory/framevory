import { useMatches, useNavigate, useParams, useRouter } from "@tanstack/react-router";
import { MessagesSquare } from "lucide-react";
import { type ReactNode, useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import { AssistantPanel } from "../features/search/AssistantPanel";
import { useSearchFeatures } from "../features/search/useSearchFeatures";
import { useCurrentOrganization } from "../lib/currentOrganization";
import { useOrganizations, useSession } from "../lib/session";
import { BottomBar } from "./BottomBar";
import { Dialog } from "./Dialog";
import { SettingsMenu } from "./SettingsMenu";
import { Sidebar } from "./Sidebar";
import { TopBar } from "./TopBar";
import { Alert, Button, Spinner } from "./ui";

/** Frame of a page: settings have their own menu; a file page sets its own margins. */
export type PageLayout = "settings" | "file";

const PADDING = "px-4 py-6 md:px-8 md:py-7";

/** Notice that the organization of the current page is suspended. */
function SuspendedNotice() {
  const { t } = useTranslation();
  const { orgSlug } = useParams({ strict: false });
  const organization = useOrganizations().data?.find((item) => item.slug === orgSlug);
  if (!organization?.suspended) return null;
  return (
    <div className="px-4 pt-4 md:px-8">
      <Alert tone="info">{t("nav.suspended", { organization: organization.name })}</Alert>
    </div>
  );
}

/** Layout for signed-in pages: skip link, sidebar, top bar, menus, the page and the assistant. */
export function AppShell({ children }: { children: ReactNode }) {
  const { t } = useTranslation();
  const [menuOpen, setMenuOpen] = useState(false);
  const [assistantOpen, setAssistantOpen] = useState(false);
  const main = useRef<HTMLElement>(null);
  const assistantButton = useRef<HTMLButtonElement>(null);
  const { organization } = useCurrentOrganization();
  const hasAssistant = useSearchFeatures(organization?.id).data?.assistant ?? false;
  const layout = useMatches({ select: (matches) => matches.at(-1)?.staticData.layout });
  const inSettings = layout === "settings";

  return (
    <div className="flex min-h-screen bg-panel md:bg-ground">
      <a
        href="#main-content"
        onClick={(event) => {
          event.preventDefault();
          main.current?.focus();
        }}
        className="sr-only z-50 rounded-lg bg-solid px-4 py-2 text-sm font-medium text-on-solid focus:not-sr-only focus:fixed focus:left-4 focus:top-4"
      >
        {t("nav.skip")}
      </a>
      <aside className="sticky top-0 hidden h-screen w-58 shrink-0 flex-col overflow-y-auto px-3 py-3.5 md:flex">
        <Sidebar inSettings={inSettings} />
      </aside>
      <div className="flex min-w-0 flex-1 flex-col bg-panel max-md:pb-20 md:my-2.5 md:mr-2.5 md:rounded-2xl md:border md:border-line">
        {layout !== "file" && (
          <TopBar
            search={!inSettings}
            assistant={
              hasAssistant && (
                <Button
                  ref={assistantButton}
                  variant="secondary"
                  aria-expanded={assistantOpen}
                  className="aria-expanded:bg-hover"
                  onClick={() => {
                    setAssistantOpen(!assistantOpen);
                  }}
                >
                  <MessagesSquare aria-hidden className="size-4" />
                  <span className="max-md:sr-only">{t("assistant.open")}</span>
                </Button>
              )
            }
          />
        )}
        <SuspendedNotice />
        <div className="flex flex-1 max-lg:flex-col">
          {inSettings && <SettingsMenu />}
          <main
            id="main-content"
            ref={main}
            tabIndex={-1}
            className={`flex min-w-0 flex-1 flex-col focus:outline-none ${layout === "file" ? "" : PADDING}`}
          >
            {inSettings ? <div className="max-w-4xl">{children}</div> : children}
          </main>
          {organization && hasAssistant && (
            <AssistantPanel
              key={organization.id}
              organization={organization}
              open={assistantOpen}
              visible={layout === undefined}
              onClose={() => {
                setAssistantOpen(false);
                assistantButton.current?.focus();
              }}
            />
          )}
        </div>
      </div>
      <BottomBar
        menuOpen={menuOpen}
        onMenu={() => {
          setMenuOpen(true);
        }}
      />
      {menuOpen && (
        <Dialog
          title={t("nav.menu")}
          size="drawer"
          onClose={() => {
            setMenuOpen(false);
          }}
        >
          <Sidebar
            inSettings={inSettings}
            onNavigate={() => {
              setMenuOpen(false);
            }}
          />
        </Dialog>
      )}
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
