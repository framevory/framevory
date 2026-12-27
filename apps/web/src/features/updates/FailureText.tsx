import { useTranslation } from "react-i18next";

import type { UpdateStep } from "./updates";

const UNSURE: ReadonlySet<UpdateStep> = new Set(["return", "interrupted"]);

/** Why an update failed and which version runs after it. */
export function FailureText({ step, from }: { step: UpdateStep; from?: string }) {
  const { t } = useTranslation();
  const result = step === "start" ? "updates.wentBack" : "updates.stillRuns";
  return (
    <>
      {t(`updates.failures.${step}`)} {from && !UNSURE.has(step) && t(result, { version: from })}
    </>
  );
}
