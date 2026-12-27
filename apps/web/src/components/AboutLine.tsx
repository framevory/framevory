import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";

import { api, unwrap } from "../lib/api/client";

const LINK = "underline underline-offset-2 hover:text-ink";

/** Show the version, the source code when set and, unless compact, the licenses. */
export function AboutLine({
  className = "",
  compact = false,
}: {
  className?: string;
  compact?: boolean;
}) {
  const { t } = useTranslation();
  const about = useQuery({
    queryKey: ["about"],
    queryFn: ({ signal }) => unwrap(api.GET("/api/v1/about", { signal })),
    staleTime: Infinity,
    retry: false,
  });
  if (!about.data) return null;
  const { version, license, source_url: source } = about.data;
  return (
    <p className={`text-xs text-muted ${className}`}>
      {compact ? t("about.version", { version }) : t("about.line", { version, license })}
      {source && (
        <>
          {" · "}
          <a href={source} target="_blank" rel="noreferrer" className={LINK}>
            {t("about.source")}
          </a>
        </>
      )}
      {!compact && (
        <>
          {" · "}
          <a href="/third-party-licenses.txt" target="_blank" rel="noreferrer" className={LINK}>
            {t("about.thirdParty")}
          </a>
        </>
      )}
    </p>
  );
}
