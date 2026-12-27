import { ChevronDown } from "lucide-react";
import { type ReactNode, useId, useState } from "react";
import { useTranslation } from "react-i18next";

import { useCurrentOrganization } from "../lib/currentOrganization";
import { useSession } from "../lib/session";
import { AboutLine } from "./AboutLine";
import { NavLink } from "./NavLink";

/** Titled group of settings links. */
function Group({ title, children }: { title: string; children: ReactNode }) {
  const id = useId();
  return (
    <div role="group" aria-labelledby={id} className="flex flex-col gap-0.5">
      <p id={id} className="truncate px-2.5 pb-1 text-xs font-semibold text-ink">
        {title}
      </p>
      {children}
    </div>
  );
}

/** Menu of the settings: the organization, the server and the person. */
export function SettingsMenu() {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const { organization } = useCurrentOrganization();
  const instanceAdmin = useSession().data?.is_instance_admin ?? false;
  const params = { orgSlug: organization?.slug ?? "" };
  const link = {
    onClick: () => {
      setOpen(false);
    },
  };
  return (
    <div className="border-line max-lg:border-b max-lg:p-4 lg:w-49 lg:shrink-0 lg:border-r lg:px-2.5 lg:py-7">
      <button
        type="button"
        aria-expanded={open}
        className="flex min-h-9 w-full items-center justify-between rounded-lg border border-line px-3 text-sm font-medium text-ink lg:hidden"
        onClick={() => {
          setOpen(!open);
        }}
      >
        {t("nav.settingsMenu")}
        <ChevronDown aria-hidden className={`size-4 ${open ? "rotate-180" : ""}`} />
      </button>
      <nav
        aria-label={t("nav.settingsMenu")}
        className={`flex-col gap-6 lg:sticky lg:top-7 lg:flex ${open ? "mt-4 flex" : "hidden"}`}
      >
        {organization && (
          <Group title={organization.name}>
            <NavLink {...link} to="/org-admin/$orgSlug/members" params={params}>
              {t("nav.members")}
            </NavLink>
            {organization.role === "admin" && (
              <>
                <NavLink {...link} to="/org-admin/$orgSlug/sources" params={params}>
                  {t("nav.sources")}
                </NavLink>
                <NavLink {...link} to="/org-admin/$orgSlug/policies" params={params}>
                  {t("nav.policies")}
                </NavLink>
                <NavLink {...link} to="/org-admin/$orgSlug/ai" params={params}>
                  {t("nav.ai")}
                </NavLink>
                <NavLink {...link} to="/org-admin/$orgSlug/usage" params={params}>
                  {t("nav.usage")}
                </NavLink>
                <NavLink {...link} to="/org-admin/$orgSlug/export" params={params}>
                  {t("nav.export")}
                </NavLink>
                <NavLink {...link} to="/org-admin/$orgSlug/jobs" params={params}>
                  {t("nav.jobs")}
                </NavLink>
                <NavLink {...link} to="/org-admin/$orgSlug/audit" params={params}>
                  {t("nav.orgAudit")}
                </NavLink>
              </>
            )}
          </Group>
        )}
        {instanceAdmin && (
          <Group title={t("nav.server")}>
            <NavLink {...link} to="/admin/users">
              {t("nav.users")}
            </NavLink>
            <NavLink {...link} to="/admin/organizations">
              {t("nav.organizations")}
            </NavLink>
            <NavLink {...link} to="/admin/providers">
              {t("nav.providers")}
            </NavLink>
            <NavLink {...link} to="/admin/health">
              {t("nav.health")}
            </NavLink>
            <NavLink {...link} to="/admin/jobs">
              {t("nav.instanceJobs")}
            </NavLink>
            <NavLink {...link} to="/admin/audit">
              {t("nav.instanceAudit")}
            </NavLink>
          </Group>
        )}
        <Group title={t("nav.you")}>
          <NavLink {...link} to="/settings/account">
            {t("nav.account")}
          </NavLink>
          <NavLink {...link} to="/settings" activeOptions={{ exact: true }}>
            {t("settings.appearance")}
          </NavLink>
        </Group>
        <AboutLine className="px-2.5" />
      </nav>
    </div>
  );
}
