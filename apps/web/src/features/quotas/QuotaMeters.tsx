import { useTranslation } from "react-i18next";

import type { Schemas } from "../../lib/api/client";
import { formatBytes } from "../../lib/format";

type QuotaStatus = Schemas["QuotaStatusOut"];
type Meter = Schemas["MeterOut"];

const BARS = { ok: "bg-muted", warning: "bg-warning-mark", exceeded: "bg-danger-mark" };
const NOTES = {
  ok: "",
  warning: "text-warning-ink",
  exceeded: "text-danger-ink",
};
const FULL_PERCENT = 100;

/** The use of an organization against each limit, with a note near and at the limit. */
export function QuotaMeters({ status }: { status: QuotaStatus }) {
  const { t, i18n } = useTranslation();
  const currency = status.quotas.ai_currency;
  const amount = (meter: Meter, value: number) => {
    if (meter.name === "storage") return formatBytes(value, i18n.language);
    if (meter.name === "ai_cost" && currency) {
      return new Intl.NumberFormat(i18n.language, { style: "currency", currency }).format(value);
    }
    return new Intl.NumberFormat(i18n.language, { maximumFractionDigits: 1 }).format(value);
  };
  if (status.meters.length === 0) {
    return <p className="text-sm text-muted">{t("quotas.none")}</p>;
  }
  return (
    <ul className="space-y-4">
      {status.meters.map((meter) => {
        const label = t(`quotas.meters.${meter.name}`);
        const text = t("quotas.of", {
          used: amount(meter, meter.used),
          limit: amount(meter, meter.limit),
        });
        const percent = Math.min(meter.percent, FULL_PERCENT);
        return (
          <li key={meter.name}>
            <div className="flex flex-wrap items-baseline justify-between gap-2 text-sm">
              <span className="font-medium text-ink">{label}</span>
              <span className="tabular-nums">{text}</span>
            </div>
            <div
              role="progressbar"
              aria-label={label}
              aria-valuemin={0}
              aria-valuemax={FULL_PERCENT}
              aria-valuenow={percent}
              aria-valuetext={text}
              className="mt-1.5 h-1.5 overflow-hidden rounded-full bg-hover"
            >
              <div
                className={`h-full rounded-full ${BARS[meter.state]}`}
                style={{ width: `${String(percent)}%` }}
              />
            </div>
            {meter.state !== "ok" && (
              <p className={`mt-1 text-sm ${NOTES[meter.state]}`}>
                {t(`quotas.states.${meter.state}`)}
              </p>
            )}
          </li>
        );
      })}
    </ul>
  );
}
