import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useParams } from "@tanstack/react-router";
import { Images, Link2, Lock, Pencil, Trash2, X } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { BACK_LINK, BackLabel } from "../../components/BackLink";
import { Dialog } from "../../components/Dialog";
import { Menu, type MenuItem } from "../../components/Menu";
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
import { ColorMark, ColorPicker } from "./colors";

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
        className={BACK_LINK}
      >
        <BackLabel>{t("collections.back")}</BackLabel>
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
  const [color, setColor] = useState(collection.color);
  const close = () => {
    setPanel(undefined);
  };
  const editor = organization.role !== "viewer";
  const path = { org_id: organization.id, collection_id: collection.id };
  const refresh = async () => {
    await queryClient.invalidateQueries({ queryKey: ["collection", organization.id] });
    await queryClient.invalidateQueries({ queryKey: ["collections", organization.id] });
    await queryClient.invalidateQueries({ queryKey: ["assets", organization.id] });
    await queryClient.invalidateQueries({ queryKey: ["home", organization.id] });
  };

  const update = useMutation({
    mutationFn: (body: NameValues) =>
      unwrap(
        api.PATCH("/api/v1/orgs/{org_id}/collections/{collection_id}", {
          params: { path },
          body: { ...body, color },
        }),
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
      await navigate({ to: "/app/$orgSlug/collections", params: { orgSlug: organization.slug } });
      await queryClient.invalidateQueries({ queryKey: ["collections", organization.id] });
    },
  });
  const removeAsset = useMutation({
    mutationFn: (assetId: string) =>
      unwrap(
        api.DELETE("/api/v1/orgs/{org_id}/collections/{collection_id}/assets/{asset_id}", {
          params: { path: { ...path, asset_id: assetId } },
        }),
      ),
    onSettled: refresh,
  });

  const actions: MenuItem[] = [];
  if (collection.can_manage) {
    actions.push({
      key: "edit",
      label: t("common.edit"),
      icon: <Pencil aria-hidden className="size-4" />,
      onSelect: () => {
        setColor(collection.color);
        setPanel("edit");
      },
    });
  }
  if (organization.role === "admin") {
    actions.push({
      key: "access",
      label: t("collections.access"),
      icon: <Lock aria-hidden className="size-4" />,
      onSelect: () => {
        setPanel("access");
      },
    });
  }
  if (collection.can_manage) {
    actions.push({
      key: "delete",
      label: t("common.delete"),
      icon: <Trash2 aria-hidden className="size-4" />,
      danger: true,
      onSelect: () => {
        if (globalThis.confirm(t("collections.confirmDelete", { name: collection.name })))
          remove.mutate();
      },
    });
  }

  return (
    <>
      <PageHeader
        title={collection.name}
        mark={<ColorMark color={collection.color} className="mr-2.5 size-3.5 rounded-sm" />}
        intro={t("collections.count", { count: collection.asset_count })}
        actions={
          <div className="flex flex-wrap gap-2">
            {editor && policies.data?.sharing_enabled && (
              <Button
                variant="secondary"
                onClick={() => {
                  setPanel("share");
                }}
              >
                <Link2 aria-hidden className="size-4" />
                {t("sharing.share")}
              </Button>
            )}
            {actions.length > 0 && <Menu label={t("common.more")} items={actions} />}
          </div>
        }
      />
      <div className="space-y-6">
        {collection.restricted && (
          <Badge icon={<Lock aria-hidden className="size-3" />}>
            {t("collections.restricted")}
          </Badge>
        )}
        {collection.description && (
          <p className="max-w-2xl whitespace-pre-line text-sm">{collection.description}</p>
        )}
        {(remove.error ?? removeAsset.error) && (
          <Alert>{errorMessage(remove.error ?? removeAsset.error, t)}</Alert>
        )}
        <AssetFeed
          organization={organization}
          queryKey={["assets", organization.id, "collection", collection.id]}
          listing={{ in: "collection", album: collection.id }}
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
              icon={<Images aria-hidden className="size-6" />}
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
                    className="mt-1 -ml-1 inline-flex items-center gap-1 rounded-md px-1 text-xs text-muted hover:bg-hover hover:text-ink"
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
          >
            <ColorPicker value={color} onChange={setColor} />
          </NameForm>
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
