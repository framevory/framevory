import { Link } from "@tanstack/react-router";
import { Lock } from "lucide-react";
import { useTranslation } from "react-i18next";

import type { Organization } from "../../lib/session";
import { AlbumCard, Badge, CARD_LINK } from "../library/Albums";
import type { Collection } from "./collections";
import { ColorMark } from "./colors";

/** Card that opens a collection. */
export function CollectionCard({
  collection,
  organization,
}: {
  collection: Collection;
  organization: Organization;
}) {
  const { t } = useTranslation();
  return (
    <AlbumCard
      coverUrl={collection.cover_url}
      link={
        <Link
          to="/app/$orgSlug/collections/$collectionId"
          params={{ orgSlug: organization.slug, collectionId: collection.id }}
          className={CARD_LINK}
        >
          <ColorMark color={collection.color} className="mr-2" />
          {collection.name}
        </Link>
      }
      facts={t("collections.count", { count: collection.asset_count })}
      badges={
        collection.restricted && (
          <Badge icon={<Lock aria-hidden className="size-3" />}>
            {t("collections.restricted")}
          </Badge>
        )
      }
    />
  );
}
