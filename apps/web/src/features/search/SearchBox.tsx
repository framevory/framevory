import { Search } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

const MAX_QUERY_LENGTH = 500;

/** Search field of the library; Ctrl K moves to it from every page. */
export function SearchBox({
  value,
  onSearch,
}: {
  value: string;
  onSearch: (text: string) => void;
}) {
  const { t } = useTranslation();
  const [text, setText] = useState(value);
  const [shown, setShown] = useState(value);
  const input = useRef<HTMLInputElement>(null);
  if (value !== shown) {
    setShown(value);
    setText(value);
  }
  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key.toLowerCase() !== "k" || !(event.ctrlKey || event.metaKey)) return;
      event.preventDefault();
      input.current?.focus();
      input.current?.select();
    };
    globalThis.addEventListener("keydown", onKeyDown);
    return () => {
      globalThis.removeEventListener("keydown", onKeyDown);
    };
  }, []);
  return (
    <form
      role="search"
      className="relative flex h-10 min-w-0 items-center rounded-lg border border-line bg-soft focus-within:outline-2 focus-within:outline-offset-2 focus-within:outline-focus max-md:order-last max-md:w-full md:max-w-xl md:flex-1"
      onSubmit={(event) => {
        event.preventDefault();
        onSearch(text.trim());
      }}
    >
      <button
        type="submit"
        aria-label={t("search.submit")}
        className="flex h-full shrink-0 items-center rounded-lg pl-3 pr-2.5 text-muted hover:text-ink"
      >
        <Search aria-hidden className="size-4" />
      </button>
      <input
        ref={input}
        type="search"
        aria-label={t("search.label")}
        aria-keyshortcuts="Control+K"
        placeholder={t("search.placeholder")}
        maxLength={MAX_QUERY_LENGTH}
        value={text}
        onChange={(event) => {
          setText(event.target.value);
        }}
        className="peer h-full min-w-0 flex-1 bg-transparent pr-3 text-sm text-ink outline-none placeholder:text-muted"
      />
      <kbd
        aria-hidden
        className="mr-2 hidden rounded-md border border-line px-1.5 py-0.5 font-sans text-[0.75rem] text-muted md:peer-placeholder-shown:block"
      >
        {t("search.shortcut")}
      </kbd>
    </form>
  );
}
