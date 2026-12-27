import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Pencil } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { Alert, Button, Field, Textarea } from "../../components/ui";
import { ApiProblem, api, unwrap } from "../../lib/api/client";
import { errorMessage } from "../../lib/errors";
import { formatDateTime } from "../../lib/format";
import type { Organization } from "../../lib/session";
import type { AssetDetail } from "./assets";
import { PanelSection } from "./PanelSection";

const MAX_CAPTION = 2000;

/** Caption written by people; editors change it against the revision they saw. */
export function CaptionCard({
  organization,
  asset,
  onReload,
}: {
  organization: Organization;
  asset: AssetDetail;
  onReload: () => Promise<AssetDetail | undefined>;
}) {
  const { t, i18n } = useTranslation();
  const queryClient = useQueryClient();
  const [draft, setDraft] = useState<string>();
  const [revision, setRevision] = useState(asset.revision);
  const [latest, setLatest] = useState<{ caption: string | null }>();
  const save = useMutation({
    mutationFn: (caption: string) =>
      unwrap(
        api.PATCH("/api/v1/orgs/{org_id}/assets/{asset_id}", {
          params: { path: { org_id: organization.id, asset_id: asset.id } },
          body: { caption, revision },
        }),
      ),
    onSuccess: async (saved) => {
      queryClient.setQueryData(["asset", organization.id, asset.id], saved);
      setDraft(undefined);
      await queryClient.invalidateQueries({ queryKey: ["assets", organization.id] });
    },
  });
  const reload = useMutation({
    mutationFn: onReload,
    onSuccess: (fresh) => {
      if (!fresh) return;
      setRevision(fresh.revision);
      setLatest({ caption: fresh.caption });
      save.reset();
    },
  });
  const conflict = save.error instanceof ApiProblem && save.error.code === "edit_conflict";
  const editor = organization.role !== "viewer";

  if (draft === undefined) {
    return (
      <PanelSection
        title={t("caption.title")}
        actions={
          editor && (
            <Button
              variant="ghost"
              className="-mr-3.5"
              onClick={() => {
                save.reset();
                setRevision(asset.revision);
                setLatest(undefined);
                setDraft(asset.caption ?? "");
              }}
            >
              <Pencil aria-hidden className="size-4" />
              {t("common.edit")}
            </Button>
          )
        }
      >
        {asset.caption ? (
          <div className="space-y-2 text-sm">
            <p className="whitespace-pre-line text-ink">{asset.caption}</p>
            {asset.caption_at && (
              <p className="text-xs text-muted">
                {t("caption.changed", { date: formatDateTime(asset.caption_at, i18n.language) })}
              </p>
            )}
          </div>
        ) : (
          <p className="text-sm text-muted">{t("caption.none")}</p>
        )}
      </PanelSection>
    );
  }
  return (
    <PanelSection title={t("caption.title")}>
      <form
        className="space-y-3"
        onSubmit={(event) => {
          event.preventDefault();
          save.mutate(draft.trim());
        }}
      >
        <Field label={t("caption.label")} hint={t("caption.hint")}>
          {(id, describedBy) => (
            <Textarea
              id={id}
              rows={4}
              autoFocus
              maxLength={MAX_CAPTION}
              aria-describedby={describedBy}
              value={draft}
              onChange={(event) => {
                setDraft(event.target.value);
              }}
            />
          )}
        </Field>
        {conflict && <Alert>{t("caption.conflict")}</Alert>}
        {latest && !conflict && (
          <Alert tone="info">
            {t("caption.latest", { caption: latest.caption ?? t("caption.none") })}
          </Alert>
        )}
        {save.isError && !conflict && <Alert>{errorMessage(save.error, t)}</Alert>}
        {reload.isError && <Alert>{errorMessage(reload.error, t)}</Alert>}
        <div className="flex flex-wrap justify-end gap-2">
          {conflict && (
            <Button
              variant="secondary"
              busy={reload.isPending}
              onClick={() => {
                reload.mutate();
              }}
            >
              {t("caption.loadLatest")}
            </Button>
          )}
          <Button
            variant="ghost"
            onClick={() => {
              setDraft(undefined);
              save.reset();
            }}
          >
            {t("common.cancel")}
          </Button>
          <Button type="submit" busy={save.isPending} disabled={conflict}>
            {t("common.save")}
          </Button>
        </div>
      </form>
    </PanelSection>
  );
}
