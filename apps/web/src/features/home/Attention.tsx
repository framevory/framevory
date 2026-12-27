import { useMutation } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { CalendarDays } from "lucide-react";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";

import { State } from "../../components/State";
import { Alert, Button, buttonClass } from "../../components/ui";
import type { Schemas } from "../../lib/api/client";
import { errorMessage } from "../../lib/errors";
import type { Organization } from "../../lib/session";
import { openConsent, RECONNECT, startReconnect } from "../org/CloudSources";
import { useUpdates } from "../updates/updates";

type Home = Schemas["HomeOut"];
type Problem = Schemas["SourceProblemOut"];

/** One thing to do: its kind, what is wrong and the action that helps. */
function Item({
  state,
  title,
  detail,
  children,
}: {
  state: ReactNode;
  title: string;
  detail: string;
  children: ReactNode;
}) {
  return (
    <li className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3 text-sm">
      <span className="w-29 shrink-0 max-sm:w-full">{state}</span>
      <p className="min-w-56 flex-1 text-muted wrap-anywhere">
        <span className="font-medium text-ink">{title}</span> {detail}
      </p>
      {children}
    </li>
  );
}

/** Source that does not synchronize; a lost sign-in starts again from here. */
function SourceItem({ organization, problem }: { organization: Organization; problem: Problem }) {
  const { t } = useTranslation();
  const reconnect = useMutation({
    mutationFn: () => startReconnect(organization.id, problem.id),
    onSuccess: openConsent,
  });
  if (problem.error_code === RECONNECT) {
    return (
      <>
        <Item
          state={<State tone="warning">{t("home.attention.signIn")}</State>}
          title={t("home.attention.signInTitle", { service: t(`sources.kinds.${problem.kind}`) })}
          detail={t("home.attention.signInDetail", { name: problem.name })}
        >
          <Button
            variant="secondary"
            busy={reconnect.isPending}
            aria-label={t("home.attention.reconnect", { name: problem.name })}
            onClick={() => {
              reconnect.mutate();
            }}
          >
            {t("sources.actions.reconnect")}
          </Button>
        </Item>
        {reconnect.isError && (
          <li className="p-4">
            <Alert>{errorMessage(reconnect.error, t)}</Alert>
          </li>
        )}
      </>
    );
  }
  return (
    <Item
      state={<State tone="danger">{t("sources.statuses.error")}</State>}
      title={t("home.attention.sourceTitle", { name: problem.name })}
      detail={
        problem.error_code
          ? t(`errors.${problem.error_code}`, {
              defaultValue: t("sources.errorCode", { code: problem.error_code }),
            })
          : ""
      }
    >
      <Link
        to="/org-admin/$orgSlug/sources"
        params={{ orgSlug: organization.slug }}
        className={buttonClass("secondary")}
      >
        {t("home.attention.openSources")}
      </Link>
    </Item>
  );
}

/** What a member can repair or review; nothing shows when there is nothing to do. */
export function Attention({ organization, home }: { organization: Organization; home: Home }) {
  const { t } = useTranslation();
  const params = { orgSlug: organization.slug };
  const { source_problems: problems, suggestion_count: events, failed_count: failed } = home;
  const updates = useUpdates().data;
  const updateFailed = updates !== undefined && updates.failure !== null;
  if (!updateFailed && problems.length === 0 && events === 0 && failed === 0) return null;
  return (
    <section aria-labelledby="attention" className="rounded-xl border border-line">
      <h2 id="attention" className="px-4 py-3.5 text-section text-ink">
        {t("home.attention.title")}
      </h2>
      <ul className="divide-y divide-line border-t border-line">
        {updateFailed && (
          <Item
            state={<State tone="danger">{t("home.attention.update")}</State>}
            title={t("home.attention.updateTitle")}
            detail={t("home.attention.updateDetail", { version: updates.current_version })}
          >
            <Link to="/admin/updates" className={buttonClass("secondary")}>
              {t("home.attention.showUpdate")}
            </Link>
          </Item>
        )}
        {problems.map((problem) => (
          <SourceItem key={problem.id} organization={organization} problem={problem} />
        ))}
        {events > 0 && (
          <Item
            state={
              <State tone="info" icon={CalendarDays}>
                {t("home.attention.review")}
              </State>
            }
            title={t("home.attention.events", { count: events })}
            detail={t("home.attention.eventsDetail", { count: events })}
          >
            <Link
              to="/app/$orgSlug/events"
              params={params}
              search={{ status: "suggested" }}
              className={buttonClass("secondary")}
            >
              {t("home.attention.reviewEvents")}
            </Link>
          </Item>
        )}
        {failed > 0 && (
          <Item
            state={<State tone="danger">{t("home.attention.failed")}</State>}
            title={t("home.attention.files", { count: failed })}
            detail={t("home.attention.filesDetail", { count: failed })}
          >
            <Link
              to="/app/$orgSlug/library"
              params={params}
              search={{ status: "failed" }}
              className={buttonClass("secondary")}
            >
              {t("home.attention.showFiles")}
            </Link>
          </Item>
        )}
      </ul>
    </section>
  );
}
