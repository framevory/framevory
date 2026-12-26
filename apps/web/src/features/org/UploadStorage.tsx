import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { Dialog } from "../../components/Dialog";
import { Alert, Button, Card, Spinner } from "../../components/ui";
import { api, type Schemas, unwrap } from "../../lib/api/client";
import { errorMessage } from "../../lib/errors";
import { ConnectionBadge } from "./ConnectionBadge";
import { orgPath, useRefresh } from "./sourceShared";
import { UploadBucket } from "./UploadBucket";

type Storage = Schemas["UploadStorageOut"];

const TYPES = ["internal", "external"] as const;
const MOVING_POLL_MS = 3000;

/** Where uploads of the organization go, with a dialog to change it. */
export function UploadStorageCard({ orgId }: { orgId: string }) {
  const { t } = useTranslation();
  const [editing, setEditing] = useState(false);
  const storage = useQuery({
    queryKey: ["upload-storage", orgId],
    queryFn: () => unwrap(api.GET("/api/v1/orgs/{org_id}/upload-storage", orgPath(orgId))),
    refetchInterval: (query) => (query.state.data?.moving ? MOVING_POLL_MS : false),
  });
  return (
    <Card title={t("sources.storage")}>
      {storage.isPending && <Spinner label={t("common.loading")} />}
      {storage.isError && <Alert>{errorMessage(storage.error, t)}</Alert>}
      {storage.data && (
        <div className="space-y-2">
          <div className="flex flex-wrap items-center gap-3">
            <h3 className="text-sm font-semibold">{t("sources.kinds.managed")}</h3>
            <ConnectionBadge connected />
            <p className="min-w-0 truncate text-sm text-neutral-500">
              {t(`sources.upload.types.${storage.data.type}`)}
              {storage.data.bucket && ` · ${storage.data.bucket}`}
            </p>
            <Button
              variant="secondary"
              className="ml-auto"
              aria-label={t("sources.upload.editLabel")}
              onClick={() => {
                setEditing(true);
              }}
            >
              {t("sources.upload.edit")}
            </Button>
          </div>
          <p className="text-sm text-neutral-600 dark:text-neutral-300">
            {t("sources.storageHint")}
          </p>
          <MoveState storage={storage.data} />
        </div>
      )}
      {editing && storage.data && (
        <UploadStorageDialog
          orgId={orgId}
          storage={storage.data}
          onClose={() => {
            setEditing(false);
          }}
        />
      )}
    </Card>
  );
}

/** Say how many uploads wait for a move or stay in another storage. */
function MoveState({ storage }: { storage: Storage }) {
  const { t } = useTranslation();
  if (storage.files_elsewhere === 0 && !storage.moving) return null;
  return (
    <p role="status" className="text-sm text-neutral-600 dark:text-neutral-300">
      {t(storage.moving ? "sources.upload.moving" : "sources.upload.elsewhere", {
        count: storage.files_elsewhere,
      })}
    </p>
  );
}

/** Dialog with a switch between the internal and an external S3 storage. */
function UploadStorageDialog({
  orgId,
  storage,
  onClose,
}: {
  orgId: string;
  storage: Storage;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const [type, setType] = useState(storage.type);
  return (
    <Dialog title={t("sources.upload.title")} onClose={onClose}>
      <div className="space-y-4">
        <fieldset>
          <legend className="sr-only">{t("sources.upload.type")}</legend>
          <div className="grid grid-cols-2 gap-1 rounded-md bg-neutral-100 p-1 dark:bg-neutral-800">
            {TYPES.map((option) => (
              <label
                key={option}
                className="cursor-pointer rounded px-3 py-2 text-center text-sm font-medium has-checked:bg-white has-checked:shadow-sm has-focus-visible:outline-2 has-focus-visible:outline-indigo-600 dark:has-checked:bg-neutral-950"
              >
                <input
                  type="radio"
                  name="storage-type"
                  value={option}
                  checked={type === option}
                  className="sr-only"
                  onChange={() => {
                    setType(option);
                  }}
                />
                {t(`sources.upload.types.${option}`)}
              </label>
            ))}
          </div>
        </fieldset>
        {type === "internal" ? (
          <InternalStorage orgId={orgId} storage={storage} onDone={onClose} />
        ) : (
          <UploadBucket orgId={orgId} storage={storage} onDone={onClose} />
        )}
      </div>
    </Dialog>
  );
}

/** Select the storage of the server and ask what happens to files in external buckets. */
function InternalStorage({
  orgId,
  storage,
  onDone,
}: {
  orgId: string;
  storage: Storage;
  onDone: () => void;
}) {
  const { t } = useTranslation();
  const refresh = useRefresh(orgId);
  const [move, setMove] = useState(false);
  const save = useMutation({
    mutationFn: () =>
      unwrap(
        api.PUT("/api/v1/orgs/{org_id}/upload-storage", {
          ...orgPath(orgId),
          body: { type: "internal", move_uploads: move },
        }),
      ),
    onSuccess: onDone,
    onSettled: refresh,
  });
  return (
    <form
      className="space-y-4"
      onSubmit={(event) => {
        event.preventDefault();
        save.mutate();
      }}
    >
      {save.error && <Alert>{errorMessage(save.error, t)}</Alert>}
      <p className="text-sm text-neutral-600 dark:text-neutral-300">
        {t("sources.upload.internalHint")}
      </p>
      {storage.external_files > 0 && (
        <label className="flex items-start gap-2 text-sm">
          <input
            type="checkbox"
            className="mt-0.5"
            checked={move}
            onChange={(event) => {
              setMove(event.target.checked);
            }}
          />
          {t("sources.upload.moveToInternal", { count: storage.external_files })}
        </label>
      )}
      <Button type="submit" busy={save.isPending}>
        {t("sources.upload.save")}
      </Button>
    </form>
  );
}
