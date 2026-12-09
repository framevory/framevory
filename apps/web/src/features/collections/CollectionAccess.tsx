import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { Dialog } from "../../components/Dialog";
import { Alert, Button, Spinner } from "../../components/ui";
import { api, type Schemas, unwrap } from "../../lib/api/client";
import { errorMessage } from "../../lib/errors";
import type { Organization } from "../../lib/session";
import type { Collection } from "./collections";

type Access = Schemas["CollectionAccessBody"];

/** Admin dialog that restricts a collection to groups. */
export function CollectionAccess({
  organization,
  collection,
  onClose,
}: {
  organization: Organization;
  collection: Collection;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const path = { org_id: organization.id, collection_id: collection.id };
  const access = useQuery({
    queryKey: ["collection-access", organization.id, collection.id],
    queryFn: ({ signal }) =>
      unwrap(
        api.GET("/api/v1/orgs/{org_id}/collections/{collection_id}/access", {
          params: { path },
          signal,
        }),
      ),
  });
  const groups = useQuery({
    queryKey: ["groups", organization.id],
    queryFn: ({ signal }) =>
      unwrap(
        api.GET("/api/v1/orgs/{org_id}/groups", {
          params: { path: { org_id: organization.id } },
          signal,
        }),
      ),
  });
  return (
    <Dialog title={t("collections.accessFor", { name: collection.name })} onClose={onClose}>
      {(access.isPending || groups.isPending) && <Spinner label={t("common.loading")} />}
      {(access.error ?? groups.error) && (
        <Alert>{errorMessage(access.error ?? groups.error, t)}</Alert>
      )}
      {access.data && groups.data && (
        <AccessForm
          organization={organization}
          collection={collection}
          initial={access.data}
          groups={groups.data}
          onDone={onClose}
        />
      )}
    </Dialog>
  );
}

/** Restricted switch and group choices. */
function AccessForm({
  organization,
  collection,
  initial,
  groups,
  onDone,
}: {
  organization: Organization;
  collection: Collection;
  initial: Access;
  groups: readonly { id: string; name: string }[];
  onDone: () => void;
}) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const [restricted, setRestricted] = useState(initial.restricted);
  const [granted, setGranted] = useState(new Set(initial.group_ids));
  const save = useMutation({
    mutationFn: () =>
      unwrap(
        api.PUT("/api/v1/orgs/{org_id}/collections/{collection_id}/access", {
          params: { path: { org_id: organization.id, collection_id: collection.id } },
          body: { restricted, group_ids: restricted ? [...granted] : [] },
        }),
      ),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["collection-access", organization.id] });
      await queryClient.invalidateQueries({ queryKey: ["collection", organization.id] });
      await queryClient.invalidateQueries({ queryKey: ["collections", organization.id] });
      onDone();
    },
  });
  return (
    <form
      className="space-y-4"
      onSubmit={(event) => {
        event.preventDefault();
        save.mutate();
      }}
    >
      <label className="flex items-start gap-3 text-sm">
        <input
          type="checkbox"
          data-autofocus
          className="mt-0.5"
          checked={restricted}
          onChange={(event) => {
            setRestricted(event.target.checked);
          }}
        />
        <span>
          <span className="block font-medium">{t("collections.restrict")}</span>
          <span className="text-neutral-600 dark:text-neutral-300">
            {t("collections.restrictHint")}
          </span>
        </span>
      </label>
      {restricted && (
        <fieldset className="space-y-2">
          <legend className="text-sm font-medium">{t("collections.groups")}</legend>
          {groups.length === 0 && (
            <p className="text-sm text-neutral-600 dark:text-neutral-300">
              {t("collections.noGroups")}
            </p>
          )}
          {groups.map((group) => (
            <label key={group.id} className="flex items-center gap-2 text-sm">
              <input
                type="checkbox"
                checked={granted.has(group.id)}
                onChange={(event) => {
                  const next = new Set(granted);
                  if (event.target.checked) next.add(group.id);
                  else next.delete(group.id);
                  setGranted(next);
                }}
              />
              {group.name}
            </label>
          ))}
        </fieldset>
      )}
      {save.isError && <Alert>{errorMessage(save.error, t)}</Alert>}
      <div className="flex justify-end">
        <Button type="submit" busy={save.isPending}>
          {t("common.save")}
        </Button>
      </div>
    </form>
  );
}
