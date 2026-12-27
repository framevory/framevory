import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useParams } from "@tanstack/react-router";
import { Contact, Pencil, Plus, Trash2 } from "lucide-react";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { useTranslation } from "react-i18next";
import { z } from "zod";

import { Dialog } from "../../components/Dialog";
import { Menu } from "../../components/Menu";
import {
  Alert,
  Button,
  Card,
  EmptyState,
  Field,
  Input,
  PageHeader,
  Spinner,
} from "../../components/ui";
import { api, type Schemas, unwrap } from "../../lib/api/client";
import { errorMessage } from "../../lib/errors";
import { usePolicies } from "../../lib/policies";
import type { Organization } from "../../lib/session";
import { OrgPage } from "../library/OrgPage";

type Person = Schemas["PersonOut"];

const personSchema = z.object({
  name: z.string().trim().min(1).max(200),
  directoryRef: z.string().trim().max(200),
});

type PersonValues = z.infer<typeof personSchema>;

/** Load the people of an organization when manual people tags are on. */
export function usePeople(orgId: string, enabled: boolean) {
  return useQuery({
    queryKey: ["people", orgId],
    queryFn: ({ signal }) =>
      unwrap(
        api.GET("/api/v1/orgs/{org_id}/people", { params: { path: { org_id: orgId } }, signal }),
      ),
    enabled,
  });
}

/** People that editors tag by hand; admins keep the list. */
export function PeoplePage() {
  const { orgSlug } = useParams({ from: "/app/$orgSlug/people" });
  return (
    <OrgPage orgSlug={orgSlug}>{(organization) => <People organization={organization} />}</OrgPage>
  );
}

/** List of people, or a note when the policy is off. */
function People({ organization }: { organization: Organization }) {
  const { t } = useTranslation();
  const policies = usePolicies(organization.id);
  const enabled = policies.data?.people_tags_enabled ?? false;
  const people = usePeople(organization.id, enabled);
  const [editing, setEditing] = useState<Person | "new">();
  const admin = organization.role === "admin";
  const queryClient = useQueryClient();
  const remove = useMutation({
    mutationFn: (personId: string) =>
      unwrap(
        api.DELETE("/api/v1/orgs/{org_id}/people/{person_id}", {
          params: { path: { org_id: organization.id, person_id: personId } },
        }),
      ),
    onSettled: () => queryClient.invalidateQueries({ queryKey: ["people", organization.id] }),
  });

  if (policies.isPending) return <Spinner label={t("common.loading")} />;
  if (policies.isError) return <Alert>{errorMessage(policies.error, t)}</Alert>;
  return (
    <>
      <PageHeader
        title={t("nav.people")}
        intro={t("people.privacy")}
        actions={
          admin &&
          enabled && (
            <Button
              onClick={() => {
                setEditing("new");
              }}
            >
              <Plus aria-hidden className="size-4" />
              {t("people.add")}
            </Button>
          )
        }
      />
      <div className="space-y-4">
        {!enabled && (
          <EmptyState
            icon={<Contact aria-hidden className="size-6" />}
            title={t("people.offTitle")}
          >
            {admin ? t("people.offAdmin") : t("people.off")}
          </EmptyState>
        )}
        {people.isPending && enabled && <Spinner label={t("common.loading")} />}
        {people.isError && <Alert>{errorMessage(people.error, t)}</Alert>}
        {remove.isError && <Alert>{errorMessage(remove.error, t)}</Alert>}
        {people.data?.length === 0 && (
          <EmptyState
            icon={<Contact aria-hidden className="size-6" />}
            title={t("people.emptyTitle")}
          >
            {admin ? t("people.emptyAdmin") : t("people.empty")}
          </EmptyState>
        )}
        {people.data && people.data.length > 0 && (
          <Card flush>
            <ul className="divide-y divide-line text-sm">
              {people.data.map((person) => (
                <li
                  key={person.id}
                  className="flex min-h-13 flex-wrap items-center gap-x-4 gap-y-1 px-4 py-2"
                >
                  <Link
                    to="/app/$orgSlug/people/$personId"
                    params={{ orgSlug: organization.slug, personId: person.id }}
                    className="min-w-0 flex-1 truncate font-medium text-ink hover:underline"
                  >
                    {person.name}
                  </Link>
                  {person.directory_ref && (
                    <span className="text-xs text-muted">{person.directory_ref}</span>
                  )}
                  <span className="text-muted tabular-nums">
                    {t("collections.count", { count: person.asset_count })}
                  </span>
                  {admin && (
                    <Menu
                      label={t("people.actionsFor", { name: person.name })}
                      items={[
                        {
                          key: "edit",
                          label: t("common.edit"),
                          icon: <Pencil aria-hidden className="size-4" />,
                          onSelect: () => {
                            setEditing(person);
                          },
                        },
                        {
                          key: "delete",
                          label: t("common.delete"),
                          icon: <Trash2 aria-hidden className="size-4" />,
                          danger: true,
                          onSelect: () => {
                            if (
                              globalThis.confirm(t("people.confirmDelete", { name: person.name }))
                            )
                              remove.mutate(person.id);
                          },
                        },
                      ]}
                    />
                  )}
                </li>
              ))}
            </ul>
          </Card>
        )}
      </div>
      {editing && (
        <PersonDialog
          organization={organization}
          person={editing === "new" ? undefined : editing}
          onClose={() => {
            setEditing(undefined);
          }}
        />
      )}
    </>
  );
}

/** Dialog that adds a person or changes one. */
function PersonDialog({
  organization,
  person,
  onClose,
}: {
  organization: Organization;
  person?: Person;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const form = useForm<PersonValues>({
    resolver: zodResolver(personSchema),
    defaultValues: { name: person?.name ?? "", directoryRef: person?.directory_ref ?? "" },
  });
  const save = useMutation({
    mutationFn: (values: PersonValues) => {
      const body = { name: values.name, directory_ref: values.directoryRef || null };
      const path = { org_id: organization.id };
      return person
        ? unwrap(
            api.PATCH("/api/v1/orgs/{org_id}/people/{person_id}", {
              params: { path: { ...path, person_id: person.id } },
              body,
            }),
          )
        : unwrap(api.POST("/api/v1/orgs/{org_id}/people", { params: { path }, body }));
    },
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["people", organization.id] });
      onClose();
    },
  });
  const errors = form.formState.errors;
  return (
    <Dialog title={person ? t("people.edit") : t("people.add")} onClose={onClose}>
      <form
        noValidate
        className="space-y-4"
        onSubmit={(event) =>
          void form.handleSubmit((values) => {
            save.mutate(values);
          })(event)
        }
      >
        <Field label={t("fields.name")} error={errors.name && t("validation.length", { max: 200 })}>
          {(id, describedBy) => (
            <Input
              id={id}
              data-autofocus
              aria-describedby={describedBy}
              {...form.register("name")}
            />
          )}
        </Field>
        <Field
          label={t("people.directoryRef")}
          hint={t("people.directoryRefHint")}
          error={errors.directoryRef && t("validation.lengthOptional", { max: 200 })}
        >
          {(id, describedBy) => (
            <Input id={id} aria-describedby={describedBy} {...form.register("directoryRef")} />
          )}
        </Field>
        {save.isError && <Alert>{errorMessage(save.error, t)}</Alert>}
        <div className="flex justify-end">
          <Button type="submit" busy={save.isPending}>
            {t("common.save")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}
