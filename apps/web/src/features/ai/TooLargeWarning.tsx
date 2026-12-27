import { useTranslation } from "react-i18next";

import { Alert } from "../../components/ui";
import type { SearchSettings } from "./searchMethods";

/** Warn that the AI model cannot compare every file, and say what helps. */
export function TooLargeWarning({ search, files }: { search: SearchSettings; files: number }) {
  const { t, i18n } = useTranslation();
  const library = new Intl.NumberFormat(i18n.language).format(search.largest_library);
  return (
    <Alert tone="warning">
      {t("ai.search.tooLarge", { library, files })}{" "}
      {t(search.embeddings_ready ? "ai.search.selectCombined" : "ai.search.addEmbeddings")}
    </Alert>
  );
}
