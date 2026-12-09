import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";

import { api, unwrap } from "../lib/api/client";

/** Show the version, the license and, when set, a link to the source code. */
export function AboutLine({ className = "" }: { className?: string }) {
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
    <p className={`text-xs text-neutral-500 dark:text-neutral-400 ${className}`}>
      {t("about.line", { version, license })}
      {source && (
        <>
          {" · "}
          <a
            href={source}
            target="_blank"
            rel="noreferrer"
            className="underline hover:text-neutral-700 dark:hover:text-neutral-200"
          >
            {t("about.source")}
          </a>
        </>
      )}
    </p>
  );
}
