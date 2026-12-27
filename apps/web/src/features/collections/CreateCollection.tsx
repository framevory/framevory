import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "@tanstack/react-router";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { Dialog } from "../../components/Dialog";
import { api, unwrap } from "../../lib/api/client";
import type { Organization } from "../../lib/session";
import { NameForm, type NameValues } from "../library/NameForm";
import { useCollections } from "./collections";
import { type CollectionColor, ColorPicker, leastUsedColor } from "./colors";

/** Dialog that creates a collection and opens it. */
export function CreateCollection({
  organization,
  onClose,
}: {
  organization: Organization;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const collections = useCollections(organization.id);
  const [picked, setPicked] = useState<CollectionColor>();
  const color = picked ?? leastUsedColor(collections.data ?? []);
  const create = useMutation({
    mutationFn: (body: NameValues) =>
      unwrap(
        api.POST("/api/v1/orgs/{org_id}/collections", {
          params: { path: { org_id: organization.id } },
          body: { ...body, color },
        }),
      ),
    onSuccess: async (collection) => {
      onClose();
      await navigate({
        to: "/app/$orgSlug/collections/$collectionId",
        params: { orgSlug: organization.slug, collectionId: collection.id },
      });
      await queryClient.invalidateQueries({ queryKey: ["collections", organization.id] });
    },
  });
  return (
    <Dialog title={t("collections.create")} onClose={onClose}>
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
