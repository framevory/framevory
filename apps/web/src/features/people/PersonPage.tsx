import { Link, useParams } from "@tanstack/react-router";
import { Contact } from "lucide-react";
import { useTranslation } from "react-i18next";

import { BACK_LINK, BackLabel } from "../../components/BackLink";
import { Alert, EmptyState, PageHeader, Spinner } from "../../components/ui";
import { api, unwrap } from "../../lib/api/client";
import { errorMessage } from "../../lib/errors";
import { usePolicies } from "../../lib/policies";
import type { Organization } from "../../lib/session";
import { AssetFeed, PAGE_SIZE } from "../library/AssetFeed";
import { OrgPage } from "../library/OrgPage";
import { usePeople } from "./PeoplePage";

/** Assets tagged with one person. */
export function PersonPage() {
  const { orgSlug, personId } = useParams({ from: "/app/$orgSlug/people/$personId" });
  return (
    <OrgPage orgSlug={orgSlug}>
      {(organization) => <PersonView organization={organization} personId={personId} />}
    </OrgPage>
  );
}

/** Name of the person and the tagged assets. */
function PersonView({ organization, personId }: { organization: Organization; personId: string }) {
  const { t } = useTranslation();
  const policies = usePolicies(organization.id);
  const enabled = policies.data?.people_tags_enabled ?? false;
  const people = usePeople(organization.id, enabled);
  const person = people.data?.find((item) => item.id === personId);
  const back = (
    <Link to="/app/$orgSlug/people" params={{ orgSlug: organization.slug }} className={BACK_LINK}>
      <BackLabel>{t("people.back")}</BackLabel>
    </Link>
  );
  if (policies.isPending || (enabled && people.isPending)) {
    return <Spinner label={t("common.loading")} />;
  }
  if (!enabled)
    return (
      <>
        {back}
        <Alert>{t("errors.people_tags_disabled")}</Alert>
      </>
    );
  if (people.isError)
    return (
      <>
        {back}
        <Alert>{errorMessage(people.error, t)}</Alert>
      </>
    );
  if (!person)
    return (
      <>
        {back}
        <Alert>{t("errors.not_found")}</Alert>
      </>
    );
  return (
    <>
      {back}
      <PageHeader
        title={person.name}
        intro={t("collections.count", { count: person.asset_count })}
      />
      <AssetFeed
        organization={organization}
        queryKey={["assets", organization.id, "person", person.id]}
        listing={{ in: "person", album: person.id }}
        label={person.name}
        load={(cursor, signal) =>
          unwrap(
            api.GET("/api/v1/orgs/{org_id}/people/{person_id}/assets", {
              params: {
                path: { org_id: organization.id, person_id: person.id },
                query: { limit: PAGE_SIZE, cursor },
              },
              signal,
            }),
          )
        }
        empty={
          <EmptyState
            icon={<Contact aria-hidden className="size-6" />}
            title={t("people.noAssetsTitle")}
          >
            {t("people.noAssets")}
          </EmptyState>
        }
      />
    </>
  );
}
