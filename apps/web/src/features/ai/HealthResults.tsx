import { Check, TriangleAlert } from "lucide-react";
import { useTranslation } from "react-i18next";

import type { Schemas } from "../../lib/api/client";

type HealthResult = Schemas["HealthResultOut"];

/** Outcome of a provider test: one line per endpoint, with the provider's message on failure. */
export function HealthResults({ results }: { results: HealthResult[] }) {
  const { t } = useTranslation();
  return (
    <ul className="mt-3 space-y-2 rounded-lg bg-soft p-3" aria-label={t("ai.testResults")}>
      {results.map((result) => (
        <li
          key={`${result.provider}-${String(result.fallback)}`}
          className="flex items-start gap-2 text-sm"
        >
          {result.ok ? (
            <Check aria-hidden className="mt-0.5 size-4 shrink-0 text-muted" />
          ) : (
            <TriangleAlert aria-hidden className="mt-0.5 size-4 shrink-0 text-danger-ink" />
          )}
          <div>
            <p>
              {t(result.fallback ? "ai.fallbackEndpoint" : "ai.primaryEndpoint")}:{" "}
              {t(`ai.providers.${result.provider}`)} · {result.model} ·{" "}
              {result.ok
                ? t("ai.testOk", { ms: result.latency_ms })
                : t(`errors.${result.error_code ?? "error"}`, {
                    defaultValue: t("ai.testFailed"),
                  })}
            </p>
            {!result.ok && result.detail && (
              <p className="text-muted">{t("ai.providerSays", { detail: result.detail })}</p>
            )}
          </div>
        </li>
      ))}
    </ul>
  );
}
