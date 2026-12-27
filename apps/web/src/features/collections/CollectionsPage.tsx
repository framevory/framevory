import { useParams } from "@tanstack/react-router";
import { Images, Plus } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { Alert, Button, EmptyState, PageHeader, Spinner } from "../../components/ui";
import { errorMessage } from "../../lib/errors";
import type { Organization } from "../../lib/session";
import { AlbumGrid } from "../library/Albums";
import { OrgPage } from "../library/OrgPage";
import { CollectionCard } from "./CollectionCard";
import { useCollections } from "./collections";
import { CreateCollection } from "./CreateCollection";

/** Collections of the organization; editors create new ones. */
export function CollectionsPage() {
  const { orgSlug } = useParams({ from: "/app/$orgSlug/collections" });
  return (
    <OrgPage orgSlug={orgSlug}>
      {(organization) => <Collections organization={organization} />}
    </OrgPage>
  );
}

/** List of collection cards with the create dialog. */
function Collections({ organization }: { organization: Organization }) {
  const { t } = useTranslation();
  const collections = useCollections(organization.id);
  const [creating, setCreating] = useState(false);
  const editor = organization.role !== "viewer";
  return (
    <>
      <PageHeader
        title={t("nav.collections")}
        actions={
          editor && (
            <Button
              onClick={() => {
                setCreating(true);
              }}
            >
              <Plus aria-hidden className="size-4" />
              {t("collections.create")}
            </Button>
          )
        }
      />
      {creating && (
        <CreateCollection
          organization={organization}
          onClose={() => {
            setCreating(false);
          }}
        />
      )}
      {collections.isPending && <Spinner label={t("common.loading")} />}
      {collections.isError && <Alert>{errorMessage(collections.error, t)}</Alert>}
      {collections.data?.length === 0 && (
        <EmptyState
          icon={<Images aria-hidden className="size-6" />}
          title={t("collections.emptyTitle")}
        >
          {editor ? t("collections.emptyEditor") : t("collections.emptyViewer")}
        </EmptyState>
      )}
      {collections.data && collections.data.length > 0 && (
        <AlbumGrid label={t("nav.collections")}>
          {collections.data.map((collection) => (
            <CollectionCard
              key={collection.id}
              collection={collection}
              organization={organization}
            />
          ))}
        </AlbumGrid>
      )}
    </>
  );
}
