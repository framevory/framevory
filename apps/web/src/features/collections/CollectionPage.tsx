import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useParams } from "@tanstack/react-router";
import { ArrowLeft, Images, Lock, Pencil, Share2, Trash2, X } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { Dialog } from "../../components/Dialog";
import { Alert, Button, EmptyState, PageHeader, Spinner } from "../../components/ui";
import { api, unwrap } from "../../lib/api/client";
import { errorMessage } from "../../lib/errors";
import { usePolicies } from "../../lib/policies";
import type { Organization } from "../../lib/session";
import { AssetFeed, PAGE_SIZE } from "../library/AssetFeed";
import { Badge } from "../library/Albums";
import { NameForm, type NameValues } from "../library/NameForm";
import { OrgPage } from "../library/OrgPage";
import { ShareDialog } from "../sharing/ShareDialog";
import { CollectionAccess } from "./CollectionAccess";
import type { Collection } from "./collections";

type Panel = "edit" | "access" | "share";

/** One collection with its assets. */
export function CollectionPage() {
  const { orgSlug, collectionId } = useParams({
    from: "/app/$orgSlug/collections/$collectionId",
  });
  return (
    <OrgPage orgSlug={orgSlug}>
      {(organization) => <CollectionView organization={organization} collectionId={collectionId} />}
    </OrgPage>
  );
}

/** Load the collection and show it, or the reason it is not shown. */
function CollectionView({
  organization,
  collectionId,
}: {
  organization: Organization;
  collectionId: string;
}) {
  const { t } = useTranslation();
  const collection = useQuery({
    queryKey: ["collection", organization.id, collectionId],
    queryFn: ({ signal }) =>
      unwrap(
        api.GET("/api/v1/orgs/{org_id}/collections/{collection_id}", {
          params: { path: { org_id: organization.id, collection_id: collectionId } },
          signal,
        }),
      ),
  });
  return (
    <>
      <Link
        to="/app/$orgSlug/collections"
        params={{ orgSlug: organization.slug }}
        className="mb-4 inline-flex items-center gap-1 text-sm text-indigo-600 hover:underline dark:text-indigo-400"
      >
        <ArrowLeft aria-hidden className="size-4" />
        {t("collections.back")}
      </Link>
      {collection.isPending && <Spinner label={t("common.loading")} />}
      {collection.isError && <Alert>{errorMessage(collection.error, t)}</Alert>}
      {collection.data && (
        <CollectionContent organization={organization} collection={collection.data} />
      )}
    </>
  );
}

/** Header actions, dialogs and assets of a loaded collection. */
function CollectionContent({
  organization,
  collection,
}: {
  organization: Organization;
  collection: Collection;
}) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const policies = usePolicies(organization.id);
  const [panel, setPanel] = useState<Panel>();
  const close = () => {
    setPanel(undefined);
  };
  const editor = organization.role !== "viewer";
  const path = { org_id: organization.id, collection_id: collection.id };
  const refresh = async () => {
    await queryClient.invalidateQueries({ queryKey: ["collection", organization.id] });
    await queryClient.invalidateQueries({ queryKey: ["collections", organization.id] });
  };

  const update = useMutation({
    mutationFn: (body: NameValues) =>
      unwrap(
        api.PATCH("/api/v1/orgs/{org_id}/collections/{collection_id}", { params: { path }, body }),
      ),
    onSuccess: async () => {
      close();
      await refresh();
    },
  });
  const remove = useMutation({
    mutationFn: () =>
      unwrap(api.DELETE("/api/v1/orgs/{org_id}/collections/{collection_id}", { params: { path } })),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["collections", organization.id] });
      await navigate({ to: "/app/$orgSlug/collections", params: { orgSlug: organization.slug } });
    },
  });
  const removeAsset = useMutation({
    mutationFn: (assetId: string) =>
      unwrap(
        api.DELETE("/api/v1/orgs/{org_id}/collections/{collection_id}/assets/{asset_id}", {
          params: { path: { ...path, asset_id: assetId } },
        }),
      ),
    onSettled: async () => {
      await queryClient.invalidateQueries({ queryKey: ["assets", organization.id] });
      await refresh();
    },
  });

  return (
    <>
      <PageHeader
        title={collection.name}
        actions={
          <div className="flex flex-wrap gap-2">
            {editor && policies.data?.sharing_enabled && (
              <Button
                variant="secondary"
                onClick={() => {
                  setPanel("share");
                }}
              >
                <Share2 aria-hidden className="size-4" />
                {t("sharing.share")}
              </Button>
            )}
            {collection.can_manage && (
              <Button
                variant="secondary"
                onClick={() => {
                  setPanel("edit");
                }}
              >
                <Pencil aria-hidden className="size-4" />
                {t("common.edit")}
              </Button>
            )}
            {organization.role === "admin" && (
              <Button
                variant="secondary"
                onClick={() => {
                  setPanel("access");
                }}
              >
                <Lock aria-hidden className="size-4" />
                {t("collections.access")}
              </Button>
            )}
            {collection.can_manage && (
              <Button
                variant="danger"
                busy={remove.isPending}
                onClick={() => {
                  if (globalThis.confirm(t("collections.confirmDelete", { name: collection.name })))
                    remove.mutate();
                }}
              >
                <Trash2 aria-hidden className="size-4" />
                {t("common.delete")}
              </Button>
            )}
          </div>
        }
      />
      <div className="space-y-6">
        {(collection.description || collection.restricted) && (
          <div className="space-y-2">
            {collection.restricted && (
              <Badge icon={<Lock aria-hidden className="size-3" />}>
                {t("collections.restricted")}
              </Badge>
            )}
            {collection.description && (
              <p className="max-w-3xl whitespace-pre-line text-sm text-neutral-600 dark:text-neutral-300">
                {collection.description}
              </p>
            )}
          </div>
        )}
        {(remove.error ?? removeAsset.error) && (
          <Alert>{errorMessage(remove.error ?? removeAsset.error, t)}</Alert>
        )}
        <AssetFeed
          organization={organization}
          queryKey={["assets", organization.id, "collection", collection.id]}
          label={collection.name}
          load={(cursor, signal) =>
            unwrap(
              api.GET("/api/v1/orgs/{org_id}/collections/{collection_id}/assets", {
                params: { path, query: { limit: PAGE_SIZE, cursor } },
                signal,
              }),
            )
          }
          empty={
            <EmptyState
              icon={<Images aria-hidden className="size-10 text-neutral-400" />}
              title={t("collections.noAssetsTitle")}
            >
              {t("collections.noAssets")}
            </EmptyState>
          }
          action={
            editor
              ? (asset, focusable) => (
                  <button
                    type="button"
                    tabIndex={focusable ? 0 : -1}
                    className="mt-1 inline-flex items-center gap-1 rounded px-1 text-xs text-neutral-600 hover:bg-neutral-100 hover:text-red-700 focus-visible:outline-2 focus-visible:outline-indigo-600 dark:text-neutral-300 dark:hover:bg-neutral-800"
                    aria-label={t("collections.removeAsset", { name: asset.name })}
                    onClick={() => {
                      removeAsset.mutate(asset.id);
                    }}
                  >
                    <X aria-hidden className="size-3" />
                    {t("common.remove")}
                  </button>
                )
              : undefined
          }
        />
      </div>
      {panel === "edit" && (
        <Dialog title={t("collections.edit")} onClose={close}>
          <NameForm
            defaults={{ name: collection.name, description: collection.description }}
            submitLabel={t("common.save")}
            busy={update.isPending}
            error={update.error}
            onSubmit={(values) => {
              update.mutate(values);
            }}
          />
        </Dialog>
      )}
      {panel === "access" && (
        <CollectionAccess organization={organization} collection={collection} onClose={close} />
      )}
      {panel === "share" && (
        <ShareDialog
          organization={organization}
          target={{ type: "collection", id: collection.id, name: collection.name }}
          onClose={close}
        />
      )}
    </>
  );
}
