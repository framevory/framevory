import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { Plus, X } from "lucide-react";
import { type ReactNode, useState } from "react";
import { useTranslation } from "react-i18next";

import { Alert, Button, Select } from "../../components/ui";
import { api, unwrap } from "../../lib/api/client";
import { errorMessage } from "../../lib/errors";
import { usePolicies } from "../../lib/policies";
import type { Organization } from "../../lib/session";
import { useCollections } from "../collections/collections";
import { type CollectionColor, ColorMark, tintClass } from "../collections/colors";
import { usePeople } from "../people/PeoplePage";
import type { AssetDetail } from "./assets";
import { PanelSection } from "./PanelSection";

interface Ref {
  id: string;
  name: string;
  color?: CollectionColor;
}

type Change = { kind: "collection" | "event" | "person"; id: string; add: boolean };

/** Names with remove buttons, and a picker that adds one more on request. */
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
  const [adding, setAdding] = useState(false);
  const present = new Set(refs.map((ref) => ref.id));
  const free = (choices ?? []).filter((choice) => !present.has(choice.id));
  return (
    <div className="grid grid-cols-[5.5rem_minmax(0,1fr)] gap-x-3 text-sm">
      <h3 className="py-1 text-muted">{label}</h3>
      <div className="flex flex-wrap items-center gap-1.5">
        {refs.length === 0 && !canChange && <p className="py-1">{t("organize.none")}</p>}
        {refs.length > 0 && (
          <ul className="contents">
            {refs.map((ref) => (
              <li
                key={ref.id}
                className={`inline-flex max-w-full items-center gap-1.5 rounded-md px-2 py-1 text-xs font-medium ${ref.color ? tintClass(ref.color) : "bg-hover text-ink"}`}
              >
                {ref.color && <ColorMark color={ref.color} />}
                {link(ref)}
                {canChange && (
                  <button
                    type="button"
                    className="-mr-1 rounded-sm p-0.5 opacity-75 hover:opacity-100"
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
        {canChange && (free.length > 0 || refs.length === 0) && !adding && (
          <button
            type="button"
            aria-label={t("organize.pick", { list: label })}
            disabled={busy || free.length === 0}
            className="inline-flex items-center gap-1 rounded-md border border-dashed border-line-strong px-2 py-0.75 text-xs font-medium text-muted hover:not-disabled:border-muted hover:not-disabled:text-ink disabled:cursor-not-allowed disabled:opacity-55"
            onClick={() => {
              setAdding(true);
            }}
          >
            <Plus aria-hidden className="size-3" />
            {t("organize.add")}
          </button>
        )}
      </div>
      {adding && (
        <RefPicker
          label={t("organize.pick", { list: label })}
          choices={free}
          onCancel={() => {
            setAdding(false);
          }}
          onPick={(id) => {
            setAdding(false);
            onChange(id, true);
          }}
        />
      )}
    </div>
  );
}

/** Form that adds one of the choices. */
function RefPicker({
  label,
  choices,
  onPick,
  onCancel,
}: {
  label: string;
  choices: readonly Ref[];
  onPick: (id: string) => void;
  onCancel: () => void;
}) {
  const { t } = useTranslation();
  const [picked, setPicked] = useState("");
  return (
    <form
      className="col-span-2 mt-2 flex flex-wrap gap-2"
      onSubmit={(event) => {
        event.preventDefault();
        if (picked) onPick(picked);
      }}
    >
      <Select
        autoFocus
        aria-label={label}
        className="min-w-0 flex-1 basis-40"
        value={picked}
        onChange={(event) => {
          setPicked(event.target.value);
        }}
      >
        <option value="">{label}</option>
        {choices.map((choice) => (
          <option key={choice.id} value={choice.id}>
            {choice.name}
          </option>
        ))}
      </Select>
      <Button type="submit" disabled={!picked}>
        {t("organize.add")}
      </Button>
      <Button variant="ghost" onClick={onCancel}>
        {t("common.cancel")}
      </Button>
    </form>
  );
}

const CHIP_LINK = "truncate hover:underline";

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
    <PanelSection title={t("organize.title")}>
      <div className="space-y-3">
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
    </PanelSection>
  );
}
