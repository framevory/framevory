import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";

import { Alert, Spinner } from "../../components/ui";
import { api, unwrap } from "../../lib/api/client";
import { errorMessage } from "../../lib/errors";
import { Detail, type Settings, Source } from "./aiShared";
import { SearchMethodForm } from "./SearchMethodForm";
import { activeMethod, missesFiles, SEARCH_KEY, type SearchSettings } from "./searchMethods";
import { TooLargeWarning } from "./TooLargeWarning";

/** The search method of the instance; instance admins change it here when it is not locked. */
export function SearchMethodCard({ settings }: { settings: Settings }) {
  const { t } = useTranslation();
  const search = useQuery({
    queryKey: SEARCH_KEY,
    queryFn: () => unwrap(api.GET("/api/v1/admin/search")),
  });
  return (
    <section className="space-y-3">
      <div>
        <h2 className="text-section text-ink">{t("ai.search.title")}</h2>
        <p className="mt-0.5 max-w-2xl text-sm text-muted">{t("ai.search.hint")}</p>
      </div>
      {search.isPending && <Spinner label={t("common.loading")} />}
      {search.isError && <Alert>{errorMessage(search.error, t)}</Alert>}
      {search.data?.editable && <SearchMethodForm search={search.data} settings={settings} />}
      {search.data && !search.data.editable && <MethodDetails search={search.data} />}
    </section>
  );
}

/** The method in use, what it lacks and the warning about a large library. */
function MethodDetails({ search }: { search: SearchSettings }) {
  const { t } = useTranslation();
  const { method, compared_files: files } = search;
  const active = activeMethod(search, method);
  return (
    <div className="space-y-3">
      <dl className="space-y-1.5 rounded-xl border border-line p-4 text-sm">
        <Detail term={t("ai.search.method")}>{t(`ai.search.methods.${method}.name`)}</Detail>
        {method !== "embeddings" && (
          <Detail term={t("ai.search.files")}>{t("ai.search.filesValue", { count: files })}</Detail>
        )}
        <Source origin={search.origin} />
      </dl>
      {active !== method && active !== "combined" && (
        <Alert tone="info">{t(`ai.search.active.${active}`)}</Alert>
      )}
      {missesFiles(search, method, files) && <TooLargeWarning search={search} files={files} />}
    </div>
  );
}
