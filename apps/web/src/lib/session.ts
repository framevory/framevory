import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback } from "react";

import { api, unwrap, type Schemas } from "./api/client";

export type CurrentUser = Schemas["CurrentUser"];
export type Organization = Schemas["OrganizationOut"];

export const sessionKey = ["me"] as const;
export const organizationsKey = ["orgs"] as const;

/** Load the signed-in user; resolves to null when nobody is signed in. */
export function useSession() {
  return useQuery({
    queryKey: sessionKey,
    queryFn: async ({ signal }) => {
      const { data, response } = await api.GET("/api/v1/me", { signal });
      if (response.status === 401) return null;
      if (!data) throw new Error(`Session check failed (${String(response.status)})`);
      return data;
    },
    retry: false,
    staleTime: 60_000,
  });
}

/** Load the organizations of the signed-in user. */
export function useOrganizations(enabled = true) {
  return useQuery({
    queryKey: organizationsKey,
    queryFn: ({ signal }) => unwrap(api.GET("/api/v1/orgs", { signal })),
    enabled,
  });
}

/** Find an organization of the signed-in user by its slug. */
export function useOrganization(slug: string) {
  const organizations = useOrganizations();
  return {
    ...organizations,
    organization: organizations.data?.find((item) => item.slug === slug),
  };
}

/** Load whether first-run setup is still required. */
export function useSetupStatus() {
  return useQuery({
    queryKey: ["setup-status"],
    queryFn: ({ signal }) => unwrap(api.GET("/api/v1/setup/status", { signal })),
    retry: false,
  });
}

/** Return a function that drops cached data after the session changes. */
export function useRefreshSession() {
  const queryClient = useQueryClient();
  return useCallback(async () => {
    await queryClient.resetQueries();
  }, [queryClient]);
}

/** Return a function that signs out and clears cached data. */
export function useSignOut() {
  const queryClient = useQueryClient();
  return useCallback(async () => {
    await api.POST("/api/v1/auth/logout");
    queryClient.setQueryData(sessionKey, null);
    queryClient.removeQueries({ predicate: (query) => query.queryKey[0] !== "me" });
  }, [queryClient]);
}
