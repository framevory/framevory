import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";

import { getJson } from "../lib/api";

interface HealthStatus {
  status: "ok";
}

/** Landing page that shows the product name and API liveness. */
export function HomePage() {
  const { t } = useTranslation();
  const health = useQuery({
    queryKey: ["health"],
    queryFn: ({ signal }) => getJson<HealthStatus>("/health", signal),
    retry: false,
  });

  let statusText = t("health.checking");
  if (health.isSuccess) statusText = t("health.online");
  if (health.isError) statusText = t("health.unavailable");

  return (
    <main className="mx-auto flex min-h-screen max-w-3xl flex-col justify-center gap-4 p-8">
      <h1 className="text-4xl font-semibold tracking-tight">{t("app.name")}</h1>
      <p className="text-lg text-neutral-600 dark:text-neutral-300">{t("app.tagline")}</p>
      <p role="status">
        {t("health.label")}: <span className="font-medium">{statusText}</span>
      </p>
    </main>
  );
}
