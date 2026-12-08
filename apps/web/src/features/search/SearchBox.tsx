import { Search } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { Button, Input } from "../../components/ui";

const MAX_QUERY_LENGTH = 500;

/** Search field for the library; the parent decides where the search goes. */
export function SearchBox({
  initial = "",
  autoFocus = false,
  onSearch,
}: {
  initial?: string;
  autoFocus?: boolean;
  onSearch: (text: string) => void;
}) {
  const { t } = useTranslation();
  const [text, setText] = useState(initial);
  return (
    <form
      role="search"
      className="flex gap-2"
      onSubmit={(event) => {
        event.preventDefault();
        onSearch(text.trim());
      }}
    >
      <div className="relative min-w-0 flex-1">
        <Search
          aria-hidden
          className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-neutral-400"
        />
        <Input
          type="search"
          aria-label={t("search.label")}
          placeholder={t("search.placeholder")}
          maxLength={MAX_QUERY_LENGTH}
          autoFocus={autoFocus}
          value={text}
          onChange={(event) => {
            setText(event.target.value);
          }}
          className="py-2.5 pl-9 text-base"
        />
      </div>
      <Button type="submit">{t("search.submit")}</Button>
    </form>
  );
}
