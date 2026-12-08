import { CircleCheck, CircleX } from "lucide-react";
import { useTranslation } from "react-i18next";

import type { Schemas } from "../../lib/api/client";

type HealthResult = Schemas["HealthResultOut"];

/** Outcome of a provider test: one line per endpoint, with the provider's message on failure. */
export function HealthResults({ results }: { results: HealthResult[] }) {
  const { t } = useTranslation();
  return (
    <ul className="mt-3 space-y-2" aria-label={t("ai.testResults")}>
      {results.map((result) => (
        <li
          key={`${result.provider}-${String(result.fallback)}`}
          className="flex items-start gap-2 text-sm"
        >
          {result.ok ? (
            <CircleCheck aria-hidden className="mt-0.5 size-4 shrink-0 text-green-600" />
          ) : (
            <CircleX aria-hidden className="mt-0.5 size-4 shrink-0 text-red-600" />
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
              <p className="text-neutral-500">{t("ai.providerSays", { detail: result.detail })}</p>
            )}
          </div>
        </li>
      ))}
    </ul>
  );
}
