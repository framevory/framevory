import { useMatch, useNavigate } from "@tanstack/react-router";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";

import { SearchBox } from "../features/search/SearchBox";
import { UploadButton } from "../features/uploads/UploadButton";
import { useCurrentOrganization } from "../lib/currentOrganization";
import { Logo } from "./Logo";

/** Bar above a page: the search of the library, the assistant and the upload button. */
export function TopBar({ search, assistant }: { search: boolean; assistant?: ReactNode }) {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const { organization } = useCurrentOrganization();
  const current = useMatch({ from: "/app/$orgSlug/search", shouldThrow: false })?.search;
  if (!organization && search) return null;
  return (
    <header
      className={`z-20 flex flex-wrap items-center gap-3 border-b border-line bg-panel px-4 py-3 md:rounded-t-2xl md:px-6 ${search ? "sticky top-0" : "md:hidden"}`}
    >
      <p className="flex min-w-0 flex-1 items-center gap-2.5 text-sm font-semibold text-ink md:hidden">
        <Logo />
        <span className="truncate">{organization?.name ?? t("app.name")}</span>
      </p>
      {organization && search && (
        <>
          <SearchBox
            value={current?.q ?? ""}
            onSearch={(text) =>
              void navigate({
                to: "/app/$orgSlug/search",
                params: { orgSlug: organization.slug },
                search: { ...current, q: text || undefined },
              })
            }
          />
          <div className="flex items-center gap-2 md:ml-auto">
            {assistant}
            {organization.role !== "viewer" && <UploadButton orgId={organization.id} />}
          </div>
        </>
      )}
    </header>
  );
}
