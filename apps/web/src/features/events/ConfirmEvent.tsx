import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { Dialog } from "../../components/Dialog";
import { Alert, Button, Field, Input } from "../../components/ui";
import { api, unwrap } from "../../lib/api/client";
import { errorMessage } from "../../lib/errors";
import type { Organization } from "../../lib/session";
import type { Event } from "./events";

/** Dialog that confirms a suggested event, optionally with a better name. */
export function ConfirmEvent({
  organization,
  event,
  onClose,
}: {
  organization: Organization;
  event: Event;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const [name, setName] = useState(event.name);
  const confirm = useMutation({
    mutationFn: () =>
      unwrap(
        api.POST("/api/v1/orgs/{org_id}/events/{event_id}/confirm", {
          params: { path: { org_id: organization.id, event_id: event.id } },
          body: { name: name.trim() || null },
        }),
      ),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["events", organization.id] });
      await queryClient.invalidateQueries({ queryKey: ["event", organization.id] });
      await queryClient.invalidateQueries({ queryKey: ["home", organization.id] });
      onClose();
    },
  });
  return (
    <Dialog title={t("events.confirmTitle")} onClose={onClose}>
      <form
        className="space-y-4"
        onSubmit={(submit) => {
          submit.preventDefault();
          confirm.mutate();
        }}
      >
        <p className="text-sm text-neutral-600 dark:text-neutral-300">{t("events.confirmHint")}</p>
        <Field label={t("fields.name")}>
          {(id) => (
            <Input
              id={id}
              data-autofocus
              maxLength={200}
              value={name}
              onChange={(change) => {
                setName(change.target.value);
              }}
            />
          )}
        </Field>
        {confirm.isError && <Alert>{errorMessage(confirm.error, t)}</Alert>}
        <div className="flex justify-end">
          <Button type="submit" busy={confirm.isPending}>
            {t("events.confirm")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}
