import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { Alert, Button, Card, Spinner } from "../../components/ui";
import { api, unwrap } from "../../lib/api/client";
import { errorMessage } from "../../lib/errors";
import { Detail, type Settings, Source } from "./aiShared";
import { SearchMethodDialog } from "./SearchMethodDialog";
import { activeMethod, missesFiles, SEARCH_KEY, type SearchSettings } from "./searchMethods";
import { TooLargeWarning } from "./TooLargeWarning";

/** The search method of the instance, with a dialog to change it. */
export function SearchMethodCard({ settings }: { settings: Settings }) {
  const { t } = useTranslation();
  const [editing, setEditing] = useState(false);
  const search = useQuery({
    queryKey: SEARCH_KEY,
    queryFn: () => unwrap(api.GET("/api/v1/admin/search")),
  });
  return (
    <Card
      title={t("ai.search.title")}
      actions={
        search.data?.editable && (
          <Button
            variant="secondary"
            aria-label={t("ai.search.edit")}
            onClick={() => {
              setEditing(true);
            }}
          >
            {t("common.edit")}
          </Button>
        )
      }
    >
      <p className="mb-3 text-sm text-neutral-600 dark:text-neutral-300">{t("ai.search.hint")}</p>
      {search.isPending && <Spinner label={t("common.loading")} />}
      {search.isError && <Alert>{errorMessage(search.error, t)}</Alert>}
      {search.data && <MethodDetails search={search.data} />}
      {editing && search.data && (
        <SearchMethodDialog
          search={search.data}
          settings={settings}
          onClose={() => {
            setEditing(false);
          }}
        />
      )}
    </Card>
  );
}

/** The method in use, what it lacks and the warning about a large library. */
function MethodDetails({ search }: { search: SearchSettings }) {
  const { t } = useTranslation();
  const { method, compared_files: files } = search;
  const active = activeMethod(search, method);
  return (
    <div className="space-y-3">
      <dl className="space-y-2 text-sm">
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
