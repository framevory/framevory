import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Download, Folder, FolderMinus, Link2, Plus, Star, X } from "lucide-react";
import { type ReactNode, useState } from "react";
import { useTranslation } from "react-i18next";

import { Menu, type MenuItem } from "../../components/Menu";
import { Alert } from "../../components/ui";
import { api, unwrap } from "../../lib/api/client";
import { errorMessage } from "../../lib/errors";
import { useCanDownload, usePolicies } from "../../lib/policies";
import type { Organization } from "../../lib/session";
import { useCollections } from "../collections/collections";
import { ColorMark } from "../collections/colors";
import { CreateCollection } from "../collections/CreateCollection";
import { ShareDialog, type ShareTarget } from "../sharing/ShareDialog";
import type { Asset } from "./assets";
import { refreshLibrary } from "./refresh";
import { MAX_SELECTED } from "./selection";

export const BAR =
  "pointer-events-none sticky bottom-20 z-30 mt-6 flex flex-col items-center gap-2 md:bottom-6";
export const BAR_BUTTON =
  "inline-flex h-9 items-center gap-2 rounded-lg px-2.5 outline-offset-0 outline-on-solid hover:not-disabled:bg-solid-hover disabled:opacity-60 sm:px-3";

/** How the list around the files takes files out of it. */
export interface Removal {
  list: "favorites" | "collection" | "event";
  remove: (assetIds: string[]) => Promise<unknown>;
}

type Panel = "new" | "share" | ShareTarget;

interface Action {
  run: () => Promise<unknown>;
  message: string;
}

/** Icon of an action with its name, which small screens show only to screen readers. */
function Label({ icon, children }: { icon: ReactNode; children: string }) {
  return (
    <>
      {icon}
      <span className="max-sm:sr-only">{children}</span>
    </>
  );
}

/** Number of selected files and the actions for all of them. */
export function SelectionBar({
  organization,
  assets,
  removal,
  onDone,
}: {
  organization: Organization;
  assets: readonly Asset[];
  removal?: Removal;
  onDone: (message?: string) => void;
}) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const canDownload = useCanDownload(organization);
  const policies = usePolicies(organization.id);
  const collections = useCollections(organization.id);
  const [panel, setPanel] = useState<Panel>();
  const editor = organization.role !== "viewer";
  const count = assets.length;
  const ids = assets.map((asset) => asset.id);
  const [first] = assets;
  const base = `/api/v1/orgs/${organization.id}/assets`;
  const file = first && count === 1 ? `${first.id}/download` : `archive?ids=${ids.join(",")}`;

  const change = useMutation({
    mutationFn: ({ run }: Action) => run(),
    onSuccess: (_, { message }) => {
      onDone(message);
    },
    onSettled: () => {
      void refreshLibrary(queryClient, organization.id);
    },
  });
  const choices: MenuItem[] = (collections.data ?? []).map((collection) => ({
    key: collection.id,
    label: collection.name,
    icon: <ColorMark color={collection.color} />,
    onSelect: () => {
      change.mutate({
        run: () =>
          unwrap(
            api.POST("/api/v1/orgs/{org_id}/collections/{collection_id}/assets", {
              params: { path: { org_id: organization.id, collection_id: collection.id } },
              body: { asset_ids: ids },
            }),
          ),
        message: t("selection.added", { count, name: collection.name }),
      });
    },
  }));
  choices.push({
    key: "new",
    label: t("collections.create"),
    icon: <Plus aria-hidden className="-mx-0.5 size-3.5" />,
    onSelect: () => {
      setPanel("new");
    },
  });
  const share = () => {
    setPanel(first && count === 1 ? { type: "asset", id: first.id, name: first.name } : "share");
  };
  const close = () => {
    setPanel(undefined);
  };

  return (
    <div className={BAR}>
      {change.isError && (
        <div className="pointer-events-auto shadow-pop">
          <Alert>{errorMessage(change.error, t)}</Alert>
        </div>
      )}
      <section
        aria-label={t("selection.label")}
        className="pointer-events-auto flex items-center gap-0.5 rounded-xl bg-solid p-1.5 text-sm font-medium text-on-solid shadow-pop"
      >
        <p role="status" className="whitespace-nowrap px-2.5 tabular-nums">
          {t(count === MAX_SELECTED ? "selection.maximum" : "selection.count", { count })}
        </p>
        {editor && (
          <Menu
            label={t("selection.add")}
            items={choices}
            trigger={
              <Label icon={<Folder aria-hidden className="size-4" />}>{t("selection.add")}</Label>
            }
            triggerClass={BAR_BUTTON}
            panelClass="bottom-full left-0 mb-3 max-h-80 w-60 overflow-y-auto"
          />
        )}
        {removal?.list !== "favorites" && (
          <button
            type="button"
            disabled={change.isPending}
            className={BAR_BUTTON}
            onClick={() => {
              change.mutate({
                run: () =>
                  unwrap(
                    api.POST("/api/v1/orgs/{org_id}/favorites", {
                      params: { path: { org_id: organization.id } },
                      body: { asset_ids: ids },
                    }),
                  ),
                message: t("selection.marked", { count }),
              });
            }}
          >
            <Label icon={<Star aria-hidden className="size-4" />}>{t("favorites.favorite")}</Label>
          </button>
        )}
        {editor && policies.data?.sharing_enabled && (
          <button type="button" className={BAR_BUTTON} onClick={share}>
            <Label icon={<Link2 aria-hidden className="size-4" />}>{t("sharing.share")}</Label>
          </button>
        )}
        {canDownload && (
          <a href={`${base}/${file}`} className={BAR_BUTTON}>
            <Label icon={<Download aria-hidden className="size-4" />}>
              {t("library.download")}
            </Label>
          </a>
        )}
        {removal && (
          <button
            type="button"
            disabled={change.isPending}
            className={BAR_BUTTON}
            onClick={() => {
              change.mutate({
                run: () => removal.remove(ids),
                message: t("selection.removed", { count }),
              });
            }}
          >
            <Label icon={<FolderMinus aria-hidden className="size-4" />}>
              {t(`selection.remove.${removal.list}`)}
            </Label>
          </button>
        )}
        <button
          type="button"
          aria-label={t("selection.clear")}
          className={BAR_BUTTON}
          onClick={() => {
            onDone();
          }}
        >
          <X aria-hidden className="size-4" />
        </button>
      </section>
      {panel === "new" && (
        <CreateCollection
          organization={organization}
          assetIds={ids}
          onClose={close}
          onCreated={async (collection) => {
            onDone(t("selection.added", { count, name: collection.name }));
            await refreshLibrary(queryClient, organization.id);
          }}
        />
      )}
      {panel === "share" && (
        <CreateCollection
          organization={organization}
          assetIds={ids}
          title={t("selection.shareTitle", { count })}
          intro={t("selection.shareIntro")}
          onClose={close}
          onCreated={async ({ id, name }) => {
            setPanel({ type: "collection", id, name });
            await refreshLibrary(queryClient, organization.id);
          }}
        />
      )}
      {typeof panel === "object" && (
        <ShareDialog organization={organization} target={panel} onClose={close} />
      )}
    </div>
  );
}
