import { useParams } from "@tanstack/react-router";
import { useEffect } from "react";

import { useOrganizations } from "./session";

const STORAGE_KEY = "fv_org";

/** Return the organization of the address, or the last one opened in this browser tab. */
export function useCurrentOrganization() {
  const { orgSlug } = useParams({ strict: false });
  const organizations = useOrganizations().data ?? [];
  const slug = orgSlug ?? sessionStorage.getItem(STORAGE_KEY);
  const organization = organizations.find((item) => item.slug === slug) ?? organizations[0];
  const current = organization?.slug;
  useEffect(() => {
    if (current) sessionStorage.setItem(STORAGE_KEY, current);
  }, [current]);
  return { organization, organizations };
}
