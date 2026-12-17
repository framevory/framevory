import { zodResolver } from "@hookform/resolvers/zod";
import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "@tanstack/react-router";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { useTranslation } from "react-i18next";
import { z } from "zod";

import { AuditTable } from "../../components/AuditTable";
import {
  Alert,
  Button,
  Card,
  CopyField,
  Field,
  Input,
  PageHeader,
  Spinner,
} from "../../components/ui";
import { api, unwrap, type Schemas } from "../../lib/api/client";
import { errorMessage } from "../../lib/errors";
import { slugify } from "../../lib/fragment";
import { organizationsKey, useSession } from "../../lib/session";
import { Badge } from "../library/Albums";
import { QuotaDialog } from "../quotas/QuotaDialog";

type AdminUser = Schemas["AdminUserOut"];
type AdminOrganization = Schemas["AdminOrganizationOut"];

const userSchema = z.object({ email: z.email(), display_name: z.string().trim().min(1).max(200) });
const orgSchema = z.object({
  name: z.string().trim().min(1).max(200),
  slug: z.string().regex(/^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/),
});

/** Instance accounts: create, disable, promote, reset and sign out. */
export function AdminUsersPage() {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const me = useSession().data;
  const [link, setLink] = useState<{ label: string; url: string }>();
  const users = useInfiniteQuery({
    queryKey: ["admin-users"],
    queryFn: ({ pageParam }) =>
      unwrap(api.GET("/api/v1/admin/users", { params: { query: { cursor: pageParam } } })),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (page) => page.next_cursor ?? undefined,
  });
  const refresh = () => queryClient.invalidateQueries({ queryKey: ["admin-users"] });
  const form = useForm<z.infer<typeof userSchema>>({ resolver: zodResolver(userSchema) });
  const create = useMutation({
    mutationFn: (body: z.infer<typeof userSchema>) =>
      unwrap(api.POST("/api/v1/admin/users", { body })),
    onSuccess: (created) => {
      form.reset({ email: "", display_name: "" });
      setLink({
        label: t("admin.passwordLinkFor", { name: created.user.display_name }),
        url: created.password_url,
      });
    },
    onSettled: refresh,
  });
  const update = useMutation({
    mutationFn: ({ user, body }: { user: AdminUser; body: Schemas["AdminUserUpdate"] }) =>
      unwrap(
        api.PATCH("/api/v1/admin/users/{user_id}", {
          params: { path: { user_id: user.id } },
          body,
        }),
      ),
    onSettled: refresh,
  });
  const reset = useMutation({
    mutationFn: (user: AdminUser) =>
      unwrap(
        api.POST("/api/v1/admin/users/{user_id}/password-reset", {
          params: { path: { user_id: user.id } },
        }),
      ),
    onSuccess: (issued, user) => {
      setLink({
        label: t("admin.passwordLinkFor", { name: user.display_name }),
        url: issued.password_url,
      });
    },
  });
  const signOut = useMutation({
    mutationFn: (user: AdminUser) =>
      unwrap(
        api.DELETE("/api/v1/admin/users/{user_id}/sessions", {
          params: { path: { user_id: user.id } },
        }),
      ),
  });
  const error = create.error ?? update.error ?? reset.error ?? signOut.error;

  return (
    <>
      <PageHeader title={t("admin.usersTitle")} />
      <div className="space-y-6">
        <Card title={t("admin.createUser")}>
          <form
            noValidate
            className="flex flex-wrap items-end gap-3"
            onSubmit={(event) =>
              void form.handleSubmit((values) => {
                create.mutate(values);
              })(event)
            }
          >
            <div className="min-w-48 flex-1">
              <Field
                label={t("fields.displayName")}
                error={form.formState.errors.display_name && t("validation.required")}
              >
                {(id, describedBy) => (
                  <Input
                    id={id}
                    aria-describedby={describedBy}
                    {...form.register("display_name")}
                  />
                )}
              </Field>
            </div>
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
            <Button type="submit" busy={create.isPending}>
              {t("admin.create")}
            </Button>
          </form>
          <p className="mt-3 text-sm text-neutral-500">{t("admin.createUserHint")}</p>
        </Card>
        {error && <Alert>{errorMessage(error, t)}</Alert>}
        {signOut.isSuccess && <Alert tone="success">{t("admin.signedOut")}</Alert>}
        {link && (
          <Card>
            <CopyField
              label={link.label}
              value={link.url}
              copyLabel={t("common.copy")}
              copiedLabel={t("common.copied")}
            />
          </Card>
        )}
        <Card title={t("admin.accounts")}>
          {users.isPending && <Spinner label={t("common.loading")} />}
          <ul className="divide-y divide-neutral-200 dark:divide-neutral-800">
            {users.data?.pages
              .flatMap((page) => page.items)
              .map((user) => (
                <li key={user.id} className="flex flex-wrap items-center gap-2 py-3 text-sm">
                  <div className="min-w-0 flex-1">
                    <p className="truncate font-medium">
                      {user.display_name}
                      {user.is_instance_admin && (
                        <span className="ml-2 rounded bg-indigo-100 px-1.5 py-0.5 text-xs text-indigo-800 dark:bg-indigo-950 dark:text-indigo-200">
                          {t("admin.instanceAdmin")}
                        </span>
                      )}
                      {user.status === "disabled" && (
                        <span className="ml-2 rounded bg-red-100 px-1.5 py-0.5 text-xs text-red-800 dark:bg-red-950 dark:text-red-200">
                          {t("admin.disabled")}
                        </span>
                      )}
                    </p>
                    <p className="truncate text-neutral-500">{user.email}</p>
                  </div>
                  {user.id !== me?.id && (
                    <>
                      <Button
                        variant="ghost"
                        onClick={() => {
                          update.mutate({
                            user,
                            body: { status: user.status === "active" ? "disabled" : "active" },
                          });
                        }}
                      >
                        {user.status === "active" ? t("admin.disable") : t("admin.enable")}
                      </Button>
                      <Button
                        variant="ghost"
                        onClick={() => {
                          update.mutate({
                            user,
                            body: { is_instance_admin: !user.is_instance_admin },
                          });
                        }}
                      >
                        {user.is_instance_admin ? t("admin.removeAdmin") : t("admin.makeAdmin")}
                      </Button>
                      <Button
                        variant="ghost"
                        onClick={() => {
                          signOut.mutate(user);
                        }}
                      >
                        {t("admin.signOutEverywhere")}
                      </Button>
                    </>
                  )}
                  <Button
                    variant="ghost"
                    onClick={() => {
                      reset.mutate(user);
                    }}
                  >
                    {t("admin.passwordLink")}
                  </Button>
                </li>
              ))}
          </ul>
          {users.hasNextPage && (
            <Button
              variant="secondary"
              busy={users.isFetchingNextPage}
              onClick={() => void users.fetchNextPage()}
            >
              {t("common.loadMore")}
            </Button>
          )}
        </Card>
      </div>
    </>
  );
}

/** All organizations of the instance; creating one makes the creator its admin. */
export function AdminOrganizationsPage() {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [limited, setLimited] = useState<AdminOrganization>();
  const organizations = useQuery({
    queryKey: ["admin-organizations"],
    queryFn: () => unwrap(api.GET("/api/v1/admin/organizations")),
  });
  const form = useForm<z.infer<typeof orgSchema>>({ resolver: zodResolver(orgSchema) });
  const create = useMutation({
    mutationFn: (body: z.infer<typeof orgSchema>) => unwrap(api.POST("/api/v1/orgs", { body })),
    onSuccess: async (created) => {
      await queryClient.invalidateQueries({ queryKey: organizationsKey });
      await navigate({ to: "/app/$orgSlug", params: { orgSlug: created.slug } });
    },
  });
  return (
    <>
      <PageHeader title={t("admin.organizationsTitle")} />
      <div className="space-y-6">
        <Card title={t("admin.createOrganization")}>
          <form
            noValidate
            className="flex flex-wrap items-end gap-3"
            onSubmit={(event) =>
              void form.handleSubmit((values) => {
                create.mutate(values);
              })(event)
            }
          >
            <div className="min-w-48 flex-1">
              <Field
                label={t("fields.organizationName")}
                error={form.formState.errors.name && t("validation.required")}
              >
                {(id, describedBy) => (
                  <Input
                    id={id}
                    aria-describedby={describedBy}
                    {...form.register("name", {
                      onChange: (event: { target: { value: string } }) => {
                        if (!form.getFieldState("slug").isDirty)
                          form.setValue("slug", slugify(event.target.value));
                      },
                    })}
                  />
                )}
              </Field>
            </div>
            <div className="min-w-48 flex-1">
              <Field
                label={t("fields.organizationSlug")}
                error={form.formState.errors.slug && t("validation.slugHint")}
              >
                {(id, describedBy) => (
                  <Input id={id} aria-describedby={describedBy} {...form.register("slug")} />
                )}
              </Field>
            </div>
            <Button type="submit" busy={create.isPending}>
              {t("admin.create")}
            </Button>
          </form>
          {create.isError && (
            <div className="mt-3">
              <Alert>{errorMessage(create.error, t)}</Alert>
            </div>
          )}
        </Card>
        <Card title={t("admin.organizations")}>
          <p className="mb-3 text-sm text-neutral-500">{t("admin.organizationsHint")}</p>
          <ul className="divide-y divide-neutral-200 dark:divide-neutral-800">
            {organizations.data?.map((item) => (
              <li key={item.id} className="flex items-center gap-3 py-2 text-sm">
                <span className="flex-1 font-medium">{item.name}</span>
                {item.deleted_at ? (
                  <Badge>{t("admin.deleting")}</Badge>
                ) : (
                  item.suspended_at && <Badge>{t("admin.suspended")}</Badge>
                )}
                <span className="font-mono text-xs text-neutral-500">{item.slug}</span>
                <Button
                  variant="ghost"
                  aria-label={t("quotas.editFor", { organization: item.name })}
                  onClick={() => {
                    setLimited(item);
                  }}
                >
                  {t("quotas.edit")}
                </Button>
              </li>
            ))}
          </ul>
        </Card>
      </div>
      {limited && (
        <QuotaDialog
          organization={limited}
          onClose={() => {
            setLimited(undefined);
          }}
        />
      )}
    </>
  );
}

/** Instance-level audit events. */
export function AdminAuditPage() {
  const { t } = useTranslation();
  return (
    <>
      <PageHeader title={t("audit.instanceTitle")} />
      <Card>
        <AuditTable
          queryKey={["instance-audit"]}
          load={(cursor) =>
            unwrap(api.GET("/api/v1/admin/audit", { params: { query: { cursor } } }))
          }
        />
      </Card>
    </>
  );
}
