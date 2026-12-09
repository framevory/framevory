import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { X } from "lucide-react";
import { type ReactNode, useId, useState } from "react";
import { useTranslation } from "react-i18next";

import { Alert, Button, Card, Select } from "../../components/ui";
import { api, unwrap } from "../../lib/api/client";
import { errorMessage } from "../../lib/errors";
import { usePolicies } from "../../lib/policies";
import type { Organization } from "../../lib/session";
import { useCollections } from "../collections/collections";
import { usePeople } from "../people/PeoplePage";
import type { AssetDetail } from "./assets";

interface Ref {
  id: string;
  name: string;
}

type Change = { kind: "collection" | "event" | "person"; id: string; add: boolean };

/** Chips with remove buttons and a picker that adds one more. */
function RefList({
  label,
  refs,
  link,
  choices,
  canChange,
  onChange,
  busy,
}: {
  label: string;
  refs: readonly Ref[];
  link: (ref: Ref) => ReactNode;
  choices: readonly Ref[] | undefined;
  canChange: boolean;
  onChange: (id: string, add: boolean) => void;
  busy: boolean;
}) {
  const { t } = useTranslation();
  const pickerId = useId();
  const [picked, setPicked] = useState("");
  const present = new Set(refs.map((ref) => ref.id));
  const free = (choices ?? []).filter((choice) => !present.has(choice.id));
  return (
    <div className="space-y-2">
      <h3 className="text-xs font-medium uppercase text-neutral-500">{label}</h3>
      {refs.length === 0 && <p className="text-sm text-neutral-500">{t("organize.none")}</p>}
      {refs.length > 0 && (
        <ul className="flex flex-wrap gap-1">
          {refs.map((ref) => (
            <li
              key={ref.id}
              className="inline-flex items-center gap-1 rounded-full bg-neutral-100 py-0.5 pl-2 pr-1 text-xs dark:bg-neutral-800"
            >
              {link(ref)}
              {canChange && (
                <button
                  type="button"
                  className="rounded-full p-0.5 hover:bg-neutral-200 focus-visible:outline-2 focus-visible:outline-indigo-600 dark:hover:bg-neutral-700"
                  aria-label={t("organize.remove", { name: ref.name, list: label })}
                  onClick={() => {
                    onChange(ref.id, false);
                  }}
                >
                  <X aria-hidden className="size-3" />
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
      {canChange && free.length > 0 && (
        <form
          className="flex gap-2"
          onSubmit={(event) => {
            event.preventDefault();
            if (!picked) return;
            onChange(picked, true);
            setPicked("");
          }}
        >
          <label htmlFor={pickerId} className="sr-only">
            {t("organize.pick", { list: label })}
          </label>
          <Select
            id={pickerId}
            value={picked}
            onChange={(event) => {
              setPicked(event.target.value);
            }}
          >
            <option value="">{t("organize.pick", { list: label })}</option>
            {free.map((choice) => (
              <option key={choice.id} value={choice.id}>
                {choice.name}
              </option>
            ))}
          </Select>
          <Button type="submit" variant="secondary" busy={busy} disabled={!picked}>
            {t("organize.add")}
          </Button>
        </form>
      )}
    </div>
  );
}

const CHIP_LINK = "hover:underline focus-visible:outline-2 focus-visible:outline-indigo-600";

/** Collections, events and people of an asset; editors change them here. */
export function OrganizeCard({
  organization,
  asset,
}: {
  organization: Organization;
  asset: AssetDetail;
}) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const editor = organization.role !== "viewer";
  const orgId = organization.id;
  const params = { orgSlug: organization.slug };
  const policies = usePolicies(orgId);
  const peopleOn = policies.data?.people_tags_enabled ?? false;
  const collections = useCollections(orgId);
  const events = useQuery({
    queryKey: ["events", orgId, "confirmed"],
    queryFn: ({ signal }) =>
      unwrap(
        api.GET("/api/v1/orgs/{org_id}/events", {
          params: { path: { org_id: orgId }, query: { status: "confirmed" } },
          signal,
        }),
      ),
    enabled: editor,
  });
  const people = usePeople(orgId, peopleOn);

  const change = useMutation({
    mutationFn: ({ kind, id, add }: Change) => {
      const base = { org_id: orgId, asset_id: asset.id };
      if (kind === "collection") {
        const path = { params: { path: { ...base, collection_id: id } } };
        const url = "/api/v1/orgs/{org_id}/collections/{collection_id}/assets/{asset_id}" as const;
        return unwrap(add ? api.PUT(url, path) : api.DELETE(url, path));
      }
      if (kind === "event") {
        const path = { params: { path: { ...base, event_id: id } } };
        const url = "/api/v1/orgs/{org_id}/events/{event_id}/assets/{asset_id}" as const;
        return unwrap(add ? api.PUT(url, path) : api.DELETE(url, path));
      }
      const path = { params: { path: { ...base, person_id: id } } };
      const url = "/api/v1/orgs/{org_id}/assets/{asset_id}/people/{person_id}" as const;
      return unwrap(add ? api.PUT(url, path) : api.DELETE(url, path));
    },
    onSettled: async () => {
      for (const key of [
        "asset",
        "assets",
        "collections",
        "collection",
        "events",
        "event",
        "people",
      ]) {
        await queryClient.invalidateQueries({ queryKey: [key, orgId] });
      }
    },
  });
  const busy = (kind: Change["kind"]) => change.isPending && change.variables.kind === kind;

  return (
    <Card title={t("organize.title")}>
      <div className="space-y-5">
        {change.isError && <Alert>{errorMessage(change.error, t)}</Alert>}
        <RefList
          label={t("nav.collections")}
          refs={asset.collections}
          choices={collections.data}
          canChange={editor}
          busy={busy("collection")}
          onChange={(id, add) => {
            change.mutate({ kind: "collection", id, add });
          }}
          link={(ref) => (
            <Link
              to="/app/$orgSlug/collections/$collectionId"
              params={{ ...params, collectionId: ref.id }}
              className={CHIP_LINK}
            >
              {ref.name}
            </Link>
          )}
        />
        <RefList
          label={t("nav.events")}
          refs={asset.events}
          choices={events.data}
          canChange={editor}
          busy={busy("event")}
          onChange={(id, add) => {
            change.mutate({ kind: "event", id, add });
          }}
          link={(ref) => (
            <Link
              to="/app/$orgSlug/events/$eventId"
              params={{ ...params, eventId: ref.id }}
              className={CHIP_LINK}
            >
              {ref.name}
            </Link>
          )}
        />
        {peopleOn && (
          <RefList
            label={t("nav.people")}
            refs={asset.people}
            choices={people.data}
            canChange={editor}
            busy={busy("person")}
            onChange={(id, add) => {
              change.mutate({ kind: "person", id, add });
            }}
            link={(ref) => (
              <Link
                to="/app/$orgSlug/people/$personId"
                params={{ ...params, personId: ref.id }}
                className={CHIP_LINK}
              >
                {ref.name}
              </Link>
            )}
          />
        )}
      </div>
    </Card>
  );
}
