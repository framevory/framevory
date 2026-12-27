import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "@tanstack/react-router";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { Dialog } from "../../components/Dialog";
import { api, unwrap } from "../../lib/api/client";
import type { Organization } from "../../lib/session";
import { NameForm, type NameValues } from "../library/NameForm";
import { type Collection, useCollections } from "./collections";
import { type CollectionColor, ColorPicker, leastUsedColor } from "./colors";

/** Dialog that creates a collection, with files if some are given, and opens it. */
export function CreateCollection({
  organization,
  assetIds = [],
  title,
  intro,
  onClose,
  onCreated,
}: {
  organization: Organization;
  assetIds?: string[];
  title?: string;
  intro?: string;
  onClose: () => void;
  onCreated?: (collection: Collection) => Promise<void>;
}) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const collections = useCollections(organization.id);
  const [picked, setPicked] = useState<CollectionColor>();
  const color = picked ?? leastUsedColor(collections.data ?? []);
  const open = async (collection: Collection) => {
    await navigate({
      to: "/app/$orgSlug/collections/$collectionId",
      params: { orgSlug: organization.slug, collectionId: collection.id },
    });
    await queryClient.invalidateQueries({ queryKey: ["collections", organization.id] });
  };
  const create = useMutation({
    mutationFn: (body: NameValues) =>
      unwrap(
        api.POST("/api/v1/orgs/{org_id}/collections", {
          params: { path: { org_id: organization.id } },
          body: { ...body, color, asset_ids: assetIds },
        }),
      ),
    onSuccess: async (collection) => {
      onClose();
      await (onCreated ?? open)(collection);
    },
  });
  return (
    <Dialog title={title ?? t("collections.create")} onClose={onClose}>
      {intro && <p className="mb-4 text-sm text-muted">{intro}</p>}
      <NameForm
        submitLabel={t("collections.createSubmit")}
        busy={create.isPending}
        error={create.error}
        onSubmit={(values) => {
          create.mutate(values);
        }}
      >
        <ColorPicker value={color} onChange={setPicked} />
      </NameForm>
    </Dialog>
  );
}
