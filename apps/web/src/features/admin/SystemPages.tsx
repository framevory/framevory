import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { Link } from "@tanstack/react-router";

import { Row, Rows } from "../../components/Rows";
import { State, type StateTone } from "../../components/State";
import { Alert, Button, Card, PageHeader, Spinner } from "../../components/ui";
import { api, type Schemas, unwrap } from "../../lib/api/client";
import { errorMessage } from "../../lib/errors";

const POLL_MS = 15_000;

const ROUTE_TONES: Record<Schemas["AiRouteOut"]["status"], StateTone> = {
  ready: "ok",
  blocked: "warning",
  not_configured: "off",
};

/** Instance AI defaults per task, read from the configuration without a provider call. */
function AiRoutes({ routes }: { routes: Schemas["AiRouteOut"][] }) {
  const { t } = useTranslation();
  return (
    <Card
      title={t("system.aiTitle")}
      hint={t("system.aiHint")}
      actions={
        <Link to="/admin/providers" className="link text-sm">
          {t("system.aiTest")}
        </Link>
      }
      flush
    >
      <Rows label={t("system.aiTitle")}>
        {routes.map((route) => (
          <Row
            key={route.task}
            title={t(`ai.tasks.${route.task}`)}
            detail={
              route.provider && (
                <>
                  {t(`ai.providers.${route.provider}`)} · {route.model}
                  {route.has_fallback && ` · ${t("system.withFallback")}`}
                </>
              )
            }
          >
            <State tone={ROUTE_TONES[route.status]}>{t(`system.aiStatuses.${route.status}`)}</State>
          </Row>
        ))}
      </Rows>
    </Card>
  );
}

/** Health of the database, Redis and managed storage. */
export function AdminHealthPage() {
  const { t } = useTranslation();
  const health = useQuery({
    queryKey: ["admin-health"],
    queryFn: ({ signal }) => unwrap(api.GET("/api/v1/admin/health", { signal })),
    refetchInterval: POLL_MS,
  });
  return (
    <>
      <PageHeader
        title={t("nav.health")}
        intro={health.data && t("system.version", { version: health.data.version })}
        actions={
          <Button
            variant="secondary"
            busy={health.isFetching}
            onClick={() => void health.refetch()}
          >
            {t("system.checkAgain")}
          </Button>
        }
      />
      {health.isPending && <Spinner label={t("common.loading")} />}
      {health.isError && <Alert>{errorMessage(health.error, t)}</Alert>}
      {health.data && (
        <div className="space-y-8">
          <Card title={t("system.services")} flush>
            <Rows label={t("system.services")}>
              {health.data.checks.map((check) => (
                <Row
                  key={check.name}
                  title={t(`system.checks.${check.name}`)}
                  detail={
                    check.error_code &&
                    t(`system.errors.${check.error_code}`, {
                      defaultValue: t(`errors.${check.error_code}`, {
                        defaultValue: check.error_code,
                      }),
                    })
                  }
                >
                  <span className="text-muted tabular-nums">
                    {t("system.latency", { ms: Math.round(check.latency_ms) })}
                  </span>
                  <State tone={check.status === "ok" ? "ok" : "danger"}>
                    {t(`system.statuses.${check.status}`)}
                  </State>
                </Row>
              ))}
            </Rows>
          </Card>
          <AiRoutes routes={health.data.ai} />
        </div>
      )}
    </>
  );
}
