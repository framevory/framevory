import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate, useParams } from "@tanstack/react-router";
import { ChevronRight, Trash2 } from "lucide-react";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { useTranslation } from "react-i18next";
import { z } from "zod";

import { Row, RowNote, Rows } from "../../components/Rows";
import {
  Alert,
  Button,
  Card,
  CopyField,
  Field,
  Input,
  PageHeader,
  Select,
  Spinner,
} from "../../components/ui";
import { api, unwrap, type Schemas } from "../../lib/api/client";
import { errorMessage } from "../../lib/errors";
import { organizationsKey, useOrganization, useSession } from "../../lib/session";

type Role = Schemas["Role"];
const ROLES: Role[] = ["viewer", "editor", "admin"];

const inviteSchema = z.object({ email: z.email(), role: z.enum(["viewer", "editor", "admin"]) });
const groupSchema = z.object({ name: z.string().trim().min(1).max(200) });

/** Members, invitations and groups of one organization. */
export function MembersPage() {
  const { t } = useTranslation();
  const { orgSlug } = useParams({ from: "/org-admin/$orgSlug/members" });
  const { organization, isPending } = useOrganization(orgSlug);
  if (isPending) return <Spinner label={t("common.loading")} />;
  if (!organization) return <Alert>{t("errors.not_found")}</Alert>;
  const isAdmin = organization.role === "admin";
  return (
    <>
      <PageHeader title={t("nav.members")} />
      <div className="space-y-8">
        <MemberList orgId={organization.id} isAdmin={isAdmin} />
        {isAdmin && <Invitations orgId={organization.id} />}
        <Groups orgId={organization.id} isAdmin={isAdmin} />
      </div>
    </>
  );
}

/** Members with role changes and removal for admins. */
function MemberList({ orgId, isAdmin }: { orgId: string; isAdmin: boolean }) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const me = useSession().data;
  const path = { params: { path: { org_id: orgId } } };
  const members = useQuery({
    queryKey: ["members", orgId],
    queryFn: () => unwrap(api.GET("/api/v1/orgs/{org_id}/members", path)),
  });
  const refresh = () => queryClient.invalidateQueries({ queryKey: ["members", orgId] });
  const changeRole = useMutation({
    mutationFn: ({ userId, role }: { userId: string; role: Role }) =>
      unwrap(
        api.PATCH("/api/v1/orgs/{org_id}/members/{user_id}", {
          params: { path: { org_id: orgId, user_id: userId } },
          body: { role },
        }),
      ),
    onSettled: refresh,
  });
  const remove = useMutation({
    mutationFn: (userId: string) =>
      unwrap(
        api.DELETE("/api/v1/orgs/{org_id}/members/{user_id}", {
          params: { path: { org_id: orgId, user_id: userId } },
        }),
      ),
    onSuccess: async (_, userId) => {
      if (userId === me?.id) {
        await queryClient.invalidateQueries({ queryKey: organizationsKey });
        await navigate({ to: "/" });
      }
    },
    onSettled: refresh,
  });
  const error = changeRole.error ?? remove.error;

  return (
    <Card title={t("members.members")} flush>
      {error && (
        <RowNote>
          <Alert>{errorMessage(error, t)}</Alert>
        </RowNote>
      )}
      {members.isPending && <Spinner label={t("common.loading")} />}
      <Rows label={t("members.members")}>
        {members.data?.map((member) => (
          <Row
            key={member.user_id}
            title={
              <>
                {member.display_name}
                {member.user_id === me?.id && (
                  <span className="font-normal text-muted"> ({t("members.you")})</span>
                )}
              </>
            }
            detail={member.email}
          >
            {isAdmin ? (
              <Select
                aria-label={t("members.roleFor", { name: member.display_name })}
                className="w-32!"
                value={member.role}
                onChange={(event) => {
                  changeRole.mutate({ userId: member.user_id, role: event.target.value as Role });
                }}
              >
                {ROLES.map((role) => (
                  <option key={role} value={role}>
                    {t(`roles.${role}`)}
                  </option>
                ))}
              </Select>
            ) : (
              <span className="text-muted">{t(`roles.${member.role}`)}</span>
            )}
            {(isAdmin || member.user_id === me?.id) && (
              <Button
                variant="ghost"
                className="-mr-2 px-2.5"
                aria-label={t("members.remove", { name: member.display_name })}
                onClick={() => {
                  if (
                    globalThis.confirm(t("members.confirmRemove", { name: member.display_name }))
                  ) {
                    remove.mutate(member.user_id);
                  }
                }}
              >
                <Trash2 aria-hidden className="size-4" />
              </Button>
            )}
          </Row>
        ))}
      </Rows>
    </Card>
  );
}

/** Invite people and manage pending invitations. */
function Invitations({ orgId }: { orgId: string }) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const path = { params: { path: { org_id: orgId } } };
  const pending = useQuery({
    queryKey: ["invitations", orgId],
    queryFn: () => unwrap(api.GET("/api/v1/orgs/{org_id}/invitations", path)),
  });
  const [link, setLink] = useState<string>();
  const form = useForm<z.infer<typeof inviteSchema>>({
    resolver: zodResolver(inviteSchema),
    defaultValues: { role: "viewer" },
  });
  const refresh = () => queryClient.invalidateQueries({ queryKey: ["invitations", orgId] });
  const invite = useMutation({
    mutationFn: (body: z.infer<typeof inviteSchema>) =>
      unwrap(api.POST("/api/v1/orgs/{org_id}/invitations", { ...path, body })),
    onSuccess: (created) => {
      setLink(created.accept_url);
      form.reset({ email: "", role: form.getValues("role") });
    },
    onSettled: refresh,
  });
  const revoke = useMutation({
    mutationFn: (invitationId: string) =>
      unwrap(
        api.DELETE("/api/v1/orgs/{org_id}/invitations/{invitation_id}", {
          params: { path: { org_id: orgId, invitation_id: invitationId } },
        }),
      ),
    onSettled: refresh,
  });

  return (
    <Card title={t("members.invitations")} flush>
      <form
        noValidate
        className="flex flex-wrap items-end gap-3 p-4"
        onSubmit={(event) =>
          void form.handleSubmit((values) => {
            invite.mutate(values);
          })(event)
        }
      >
        <div className="min-w-56 flex-1">
          <Field
            label={t("fields.email")}
            error={form.formState.errors.email && t("validation.email")}
          >
            {(id, describedBy) => (
              <Input
                id={id}
                type="email"
                aria-describedby={describedBy}
                {...form.register("email")}
              />
            )}
          </Field>
        </div>
        <div className="w-36">
          <Field label={t("fields.role")}>
            {(id) => (
              <Select id={id} {...form.register("role")}>
                {ROLES.map((role) => (
                  <option key={role} value={role}>
                    {t(`roles.${role}`)}
                  </option>
                ))}
              </Select>
            )}
          </Field>
        </div>
        <Button type="submit" busy={invite.isPending}>
          {t("members.invite")}
        </Button>
      </form>
      {invite.isError && (
        <RowNote>
          <Alert>{errorMessage(invite.error, t)}</Alert>
        </RowNote>
      )}
      {link && (
        <div className="space-y-3 px-4 pb-4">
          <Alert tone="info">{t("members.shareLink")}</Alert>
          <CopyField
            label={t("members.invitationLink")}
            value={link}
            copyLabel={t("common.copy")}
            copiedLabel={t("common.copied")}
          />
        </div>
      )}
      <div className="border-t border-line">
        <Rows label={t("members.invitations")}>
          {pending.data?.map((item) => (
            <Row key={item.id} title={item.email} detail={t(`roles.${item.role}`)}>
              <Button
                variant="ghost"
                onClick={() => {
                  revoke.mutate(item.id);
                }}
              >
                {t("members.revoke")}
              </Button>
            </Row>
          ))}
        </Rows>
        {pending.data?.length === 0 && <RowNote>{t("members.noInvitations")}</RowNote>}
      </div>
    </Card>
  );
}

/** Groups and their members. */
function Groups({ orgId, isAdmin }: { orgId: string; isAdmin: boolean }) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const path = { params: { path: { org_id: orgId } } };
  const groups = useQuery({
    queryKey: ["groups", orgId],
    queryFn: () => unwrap(api.GET("/api/v1/orgs/{org_id}/groups", path)),
  });
  const [open, setOpen] = useState<string>();
  const form = useForm<z.infer<typeof groupSchema>>({ resolver: zodResolver(groupSchema) });
  const refresh = () => queryClient.invalidateQueries({ queryKey: ["groups", orgId] });
  const create = useMutation({
    mutationFn: (body: z.infer<typeof groupSchema>) =>
      unwrap(api.POST("/api/v1/orgs/{org_id}/groups", { ...path, body })),
    onSuccess: () => {
      form.reset({ name: "" });
    },
    onSettled: refresh,
  });
  const remove = useMutation({
    mutationFn: (groupId: string) =>
      unwrap(
        api.DELETE("/api/v1/orgs/{org_id}/groups/{group_id}", {
          params: { path: { org_id: orgId, group_id: groupId } },
        }),
      ),
    onSettled: refresh,
  });

  return (
    <Card title={t("members.groups")} flush>
      {isAdmin && (
        <form
          noValidate
          className="flex items-end gap-3 border-b border-line p-4"
          onSubmit={(event) =>
            void form.handleSubmit((values) => {
              create.mutate(values);
            })(event)
          }
        >
          <div className="flex-1">
            <Field
              label={t("fields.groupName")}
              error={form.formState.errors.name && t("validation.required")}
            >
              {(id, describedBy) => (
                <Input id={id} aria-describedby={describedBy} {...form.register("name")} />
              )}
            </Field>
          </div>
          <Button type="submit" busy={create.isPending}>
            {t("members.createGroup")}
          </Button>
        </form>
      )}
      {(create.error ?? remove.error) && (
        <RowNote>
          <Alert>{errorMessage(create.error ?? remove.error, t)}</Alert>
        </RowNote>
      )}
      <Rows label={t("members.groups")}>
        {groups.data?.map((group) => (
          <Row
            key={group.id}
            title={
              <button
                type="button"
                aria-expanded={open === group.id}
                className="flex items-center gap-1.5 rounded-md text-left hover:underline"
                onClick={() => {
                  setOpen(open === group.id ? undefined : group.id);
                }}
              >
                <ChevronRight
                  aria-hidden
                  className={`size-4 shrink-0 text-muted ${open === group.id ? "rotate-90" : ""}`}
                />
                {group.name}
                <span className="font-normal text-muted">({group.member_count})</span>
              </button>
            }
            below={
              open === group.id && (
                <GroupMembers
                  orgId={orgId}
                  groupId={group.id}
                  isAdmin={isAdmin}
                  onChange={refresh}
                />
              )
            }
          >
            {isAdmin && (
              <Button
                variant="ghost"
                className="-mr-2 px-2.5"
                aria-label={t("members.deleteGroup", { name: group.name })}
                onClick={() => {
                  if (globalThis.confirm(t("members.confirmDeleteGroup", { name: group.name })))
                    remove.mutate(group.id);
                }}
              >
                <Trash2 aria-hidden className="size-4" />
              </Button>
            )}
          </Row>
        ))}
      </Rows>
      {groups.data?.length === 0 && <RowNote>{t("members.noGroups")}</RowNote>}
    </Card>
  );
}

/** Members of one group with add and remove actions for admins. */
function GroupMembers({
  orgId,
  groupId,
  isAdmin,
  onChange,
}: {
  orgId: string;
  groupId: string;
  isAdmin: boolean;
  onChange: () => Promise<void>;
}) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const params = { params: { path: { org_id: orgId, group_id: groupId } } };
  const members = useQuery({
    queryKey: ["group-members", groupId],
    queryFn: () => unwrap(api.GET("/api/v1/orgs/{org_id}/groups/{group_id}/members", params)),
  });
  const orgMembers = useQuery({
    queryKey: ["members", orgId],
    queryFn: () =>
      unwrap(api.GET("/api/v1/orgs/{org_id}/members", { params: { path: { org_id: orgId } } })),
    enabled: isAdmin,
  });
  const [selected, setSelected] = useState("");
  const refresh = async () => {
    await queryClient.invalidateQueries({ queryKey: ["group-members", groupId] });
    await onChange();
  };
  const add = useMutation({
    mutationFn: (userId: string) =>
      unwrap(
        api.PUT("/api/v1/orgs/{org_id}/groups/{group_id}/members/{user_id}", {
          params: { path: { org_id: orgId, group_id: groupId, user_id: userId } },
        }),
      ),
    onSuccess: () => {
      setSelected("");
    },
    onSettled: refresh,
  });
  const remove = useMutation({
    mutationFn: (userId: string) =>
      unwrap(
        api.DELETE("/api/v1/orgs/{org_id}/groups/{group_id}/members/{user_id}", {
          params: { path: { org_id: orgId, group_id: groupId, user_id: userId } },
        }),
      ),
    onSettled: refresh,
  });
  const inGroup = new Set(members.data?.map((member) => member.user_id));
  const candidates = orgMembers.data?.filter((member) => !inGroup.has(member.user_id)) ?? [];

  return (
    <div className="mt-1 space-y-2 pl-5.5">
      <ul className="space-y-1">
        {members.data?.map((member) => (
          <li key={member.user_id} className="flex items-center gap-2 text-sm">
            <span className="flex-1">
              {member.display_name} <span className="text-muted">{member.email}</span>
            </span>
            {isAdmin && (
              <Button
                variant="ghost"
                onClick={() => {
                  remove.mutate(member.user_id);
                }}
              >
                {t("members.removeFromGroup")}
              </Button>
            )}
          </li>
        ))}
      </ul>
      {isAdmin && candidates.length > 0 && (
        <div className="flex gap-2">
          <Select
            aria-label={t("members.addToGroup")}
            value={selected}
            onChange={(event) => {
              setSelected(event.target.value);
            }}
          >
            <option value="">{t("members.chooseMember")}</option>
            {candidates.map((member) => (
              <option key={member.user_id} value={member.user_id}>
                {member.display_name}
              </option>
            ))}
          </Select>
          <Button
            variant="secondary"
            disabled={!selected}
            busy={add.isPending}
            onClick={() => {
              add.mutate(selected);
            }}
          >
            {t("members.add")}
          </Button>
        </div>
      )}
    </div>
  );
}
