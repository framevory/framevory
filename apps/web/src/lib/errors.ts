import type { TFunction } from "i18next";

import { ApiProblem } from "./api/client";

/** Return a translated, user-facing message for any error. */
export function errorMessage(error: unknown, t: TFunction): string {
  if (error instanceof ApiProblem) {
    return t(`errors.${error.code}`, { defaultValue: error.message, detail: error.message });
  }
  return t("errors.network");
}
