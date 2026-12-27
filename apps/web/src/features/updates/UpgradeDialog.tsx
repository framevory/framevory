import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "@tanstack/react-router";
import { ArrowRight, Check } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { Dialog } from "../../components/Dialog";
import { Alert, Button, Field, Input } from "../../components/ui";
import { api, ApiProblem, unwrap } from "../../lib/api/client";
import { errorMessage } from "../../lib/errors";
import { UPDATES_KEY, type Updates } from "./updates";

type Release = NonNullable<Updates["available"]>;

/** One version with its label. */
function Version({ label, value, strong }: { label: string; value: string; strong?: boolean }) {
  return (
    <p className="min-w-0 flex-1">
      <span className="block text-xs text-muted">{label}</span>{" "}
      <span
        className={`text-base font-semibold wrap-anywhere ${strong ? "text-ink" : "text-body"}`}
      >
        {value}
      </span>
    </p>
  );
}

/** What the new version brings, as far as its release notes tell it. */
function News({ release }: { release: Release }) {
  const { t } = useTranslation();
  return (
    <div>
      <div className="flex flex-wrap items-baseline justify-between gap-x-4">
        <h3 className="text-sm font-semibold text-ink">{t("updates.news")}</h3>
        {release.page_url && (
          <a href={release.page_url} target="_blank" rel="noreferrer" className="link text-sm">
            {t("updates.allNotes")}
          </a>
        )}
      </div>
      {release.highlights.length > 0 && (
        <ul className="mt-2 space-y-1.5 text-sm">
          {release.highlights.map((item) => (
            <li key={item} className="flex items-start gap-2.5">
              <Check aria-hidden className="mt-0.5 size-4 shrink-0 text-muted" />
              <span className="min-w-0 wrap-anywhere">{item}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** Confirm the new version with a password, start it and follow it on its own page. */
export function UpgradeDialog({
  updates,
  release,
  onClose,
}: {
  updates: Updates;
  release: Release;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const [password, setPassword] = useState("");
  const [missing, setMissing] = useState(false);
  const start = useMutation({
    mutationFn: () =>
      unwrap(
        api.POST("/api/v1/admin/updates/start", { body: { version: release.version, password } }),
      ),
    onSuccess: (started) => {
      queryClient.setQueryData(UPDATES_KEY, started);
      return navigate({ to: "/upgrade" });
    },
  });
  const refused = start.error instanceof ApiProblem && start.error.code === "invalid_credentials";
  let fieldError: string | undefined;
  if (missing) fieldError = t("updates.enterPassword");
  else if (refused) fieldError = t("updates.wrongPassword");
  return (
    <Dialog title={t("updates.dialogTitle")} onClose={onClose}>
      <form
        noValidate
        className="space-y-5"
        onSubmit={(event) => {
          event.preventDefault();
          const empty = updates.needs_password && !password;
          setMissing(empty);
          if (!empty) start.mutate();
        }}
      >
        {start.isError && !refused && <Alert>{errorMessage(start.error, t)}</Alert>}
        <div className="flex items-center gap-4 rounded-xl border border-line bg-soft px-4 py-3">
          <Version label={t("updates.yours")} value={updates.current_version} />
          <ArrowRight aria-hidden className="size-4.5 shrink-0 text-muted" />
          <Version label={t("updates.new")} value={release.version} strong />
        </div>
        <News release={release} />
        <Alert tone="info">{t("updates.pause")}</Alert>
        {updates.needs_password && (
          <Field label={t("updates.password")} error={fieldError}>
            {(id, describedBy) => (
              <Input
                id={id}
                type="password"
                autoComplete="current-password"
                data-autofocus
                aria-describedby={describedBy}
                aria-invalid={fieldError !== undefined}
                value={password}
                onChange={(event) => {
                  setPassword(event.target.value);
                }}
              />
            )}
          </Field>
        )}
        <div className="flex flex-wrap justify-end gap-2">
          <Button variant="ghost" onClick={onClose}>
            {t("common.cancel")}
          </Button>
          <Button type="submit" busy={start.isPending}>
            {t("updates.start")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}
