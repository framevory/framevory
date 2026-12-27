import { useNavigate } from "@tanstack/react-router";
import {
  CalendarDays,
  ChevronsUpDown,
  CloudUpload,
  Contact,
  Copy,
  Ellipsis,
  Folder,
  House,
  LayoutGrid,
  Link2,
  LogOut,
  Moon,
  Plus,
  SlidersHorizontal,
  Star,
  UserRound,
} from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { useCollections } from "../features/collections/collections";
import { ColorMark } from "../features/collections/colors";
import { CreateCollection } from "../features/collections/CreateCollection";
import { UpgradeLink } from "../features/updates/UpgradeLink";
import { UploadBadge } from "../features/uploads/UploadBadge";
import { useCurrentOrganization } from "../lib/currentOrganization";
import { usePolicies } from "../lib/policies";
import { type Organization, useSession, useSignOut } from "../lib/session";
import { AboutLine } from "./AboutLine";
import { Logo } from "./Logo";
import { Menu } from "./Menu";
import { NavLink } from "./NavLink";

const ICON = "size-4 shrink-0";
const LISTED_COLLECTIONS = 5;

interface SidebarProps {
  inSettings: boolean;
  onNavigate?: () => void;
}

/** Organization, pages, collections, settings and account of the signed-in person. */
export function Sidebar({ inSettings, onNavigate }: SidebarProps) {
  const { t } = useTranslation();
  const { organization, organizations } = useCurrentOrganization();
  const policies = usePolicies(organization?.id);
  const link = { onClick: onNavigate };
  const editor = organization !== undefined && organization.role !== "viewer";
  const params = { orgSlug: organization?.slug ?? "" };
  return (
    <div className="flex flex-1 flex-col">
      <OrganizationSwitcher
        current={organization}
        organizations={organizations}
        onNavigate={onNavigate}
      />
      <nav aria-label={t("nav.main")} className="mt-3 flex flex-1 flex-col gap-0.5">
        {organization && (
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
              icon={<LayoutGrid aria-hidden className={ICON} />}
            >
              {t("nav.library")}
            </NavLink>
            <NavLink
              {...link}
              to="/app/$orgSlug/favorites"
              params={params}
              icon={<Star aria-hidden className={ICON} />}
            >
              {t("nav.favorites")}
            </NavLink>
            <NavLink
              {...link}
              to="/app/$orgSlug/events"
              params={params}
              icon={<CalendarDays aria-hidden className={ICON} />}
            >
              {t("nav.events")}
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
            <CollectionLinks organization={organization} onNavigate={onNavigate} />
          </>
        )}
        <div className="mt-auto flex flex-col gap-0.5 pt-8">
          <UpgradeLink onNavigate={onNavigate} />
          {editor && (
            <>
              <NavLink
                {...link}
                to="/app/$orgSlug/uploads"
                params={params}
                icon={<CloudUpload aria-hidden className={ICON} />}
              >
                {t("nav.uploads")}
                <UploadBadge orgId={organization.id} />
              </NavLink>
              <NavLink
                {...link}
                to="/app/$orgSlug/shared"
                params={params}
                icon={<Link2 aria-hidden className={ICON} />}
              >
                {t("nav.shared")}
              </NavLink>
            </>
          )}
          {organization ? (
            <NavLink
              {...link}
              to="/org-admin/$orgSlug/members"
              params={params}
              within={inSettings}
              icon={<SlidersHorizontal aria-hidden className={ICON} />}
            >
              {t("nav.settings")}
            </NavLink>
          ) : (
            <NavLink
              {...link}
              to="/settings/account"
              within={inSettings}
              icon={<SlidersHorizontal aria-hidden className={ICON} />}
            >
              {t("nav.settings")}
            </NavLink>
          )}
        </div>
      </nav>
      <AccountMenu onNavigate={onNavigate} />
      <AboutLine compact className="mt-2 px-2.5" />
    </div>
  );
}

/** The organization in use; a person with more than one can change it here. */
function OrganizationSwitcher({
  current,
  organizations,
  onNavigate,
}: {
  current: Organization | undefined;
  organizations: Organization[];
  onNavigate?: () => void;
}) {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const box = "flex h-11 items-center gap-2.5 rounded-lg px-2 text-sm font-semibold text-ink";
  if (organizations.length < 2) {
    return (
      <p className={box}>
        <Logo />
        <span className="truncate">{current?.name ?? t("app.name")}</span>
      </p>
    );
  }
  return (
    <label className={`relative ${box} hover:bg-hover`}>
      <Logo />
      <span className="sr-only">{t("nav.organization")}</span>
      <select
        className="absolute inset-0 w-full appearance-none truncate rounded-lg bg-transparent pl-10.5 pr-8"
        value={current?.slug}
        onChange={(event) => {
          onNavigate?.();
          void navigate({ to: "/app/$orgSlug/home", params: { orgSlug: event.target.value } });
        }}
      >
        {organizations.map((item) => (
          <option key={item.id} value={item.slug} className="bg-raised">
            {item.name}
          </option>
        ))}
      </select>
      <ChevronsUpDown aria-hidden className="pointer-events-none ml-auto size-4 text-muted" />
    </label>
  );
}

/** The first collections, a link to all of them and, for editors, a button for a new one. */
function CollectionLinks({
  organization,
  onNavigate,
}: {
  organization: Organization;
  onNavigate?: () => void;
}) {
  const { t } = useTranslation();
  const collections = useCollections(organization.id);
  const [creating, setCreating] = useState(false);
  const params = { orgSlug: organization.slug };
  return (
    <>
      <div className="mt-4 flex min-h-8 items-center justify-between pl-2.5 pr-1">
        <span className="text-xs text-muted">{t("nav.collections")}</span>
        {organization.role !== "viewer" && (
          <button
            type="button"
            aria-label={t("collections.create")}
            className="rounded-lg p-1.5 text-muted hover:bg-hover hover:text-ink"
            onClick={() => {
              setCreating(true);
            }}
          >
            <Plus aria-hidden className="size-4" />
          </button>
        )}
      </div>
      {collections.data?.slice(0, LISTED_COLLECTIONS).map((collection) => (
        <NavLink
          key={collection.id}
          onClick={onNavigate}
          to="/app/$orgSlug/collections/$collectionId"
          params={{ ...params, collectionId: collection.id }}
          icon={<ColorMark color={collection.color} className="mx-[3px]" />}
        >
          <span className="truncate">{collection.name}</span>
        </NavLink>
      ))}
      <NavLink
        onClick={onNavigate}
        to="/app/$orgSlug/collections"
        params={params}
        activeOptions={{ exact: true }}
        icon={<Folder aria-hidden className={ICON} />}
      >
        {t("home.allCollections")}
      </NavLink>
      {creating && (
        <CreateCollection
          organization={organization}
          onClose={() => {
            setCreating(false);
          }}
        />
      )}
    </>
  );
}

/** Return the first letters of at most two words of a name. */
function initials(name: string): string {
  const words = name.trim().split(/\s+/);
  return [words[0], words.length > 1 ? words.at(-1) : undefined]
    .map((word) => Array.from(word ?? "")[0] ?? "")
    .join("")
    .toUpperCase();
}

/** Name of the signed-in person, with the account pages and the sign-out action. */
function AccountMenu({ onNavigate }: { onNavigate?: () => void }) {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const signOut = useSignOut();
  const name = useSession().data?.display_name ?? "";
  return (
    <div className="mt-2">
      <Menu
        label={t("nav.accountMenu", { name })}
        panelClass="bottom-full left-0 right-0 mb-1"
        triggerClass="flex h-11.5 w-full items-center gap-2.5 rounded-lg px-2 text-left text-sm hover:bg-hover"
        trigger={
          <>
            <span
              aria-hidden
              className="flex size-7 shrink-0 items-center justify-center rounded-full bg-hover text-[0.75rem] font-semibold"
            >
              {initials(name)}
            </span>
            <span className="min-w-0 flex-1 truncate">{name}</span>
            <Ellipsis aria-hidden className="size-4 text-muted" />
          </>
        }
        items={[
          {
            key: "account",
            label: t("nav.account"),
            icon: <UserRound aria-hidden className={ICON} />,
            onSelect: () => {
              onNavigate?.();
              void navigate({ to: "/settings/account" });
            },
          },
          {
            key: "appearance",
            label: t("settings.appearance"),
            icon: <Moon aria-hidden className={ICON} />,
            onSelect: () => {
              onNavigate?.();
              void navigate({ to: "/settings" });
            },
          },
          {
            key: "sign-out",
            label: t("nav.signOut"),
            icon: <LogOut aria-hidden className={ICON} />,
            onSelect: () => void signOut().then(() => navigate({ to: "/login" })),
          },
        ]}
      />
    </div>
  );
}
