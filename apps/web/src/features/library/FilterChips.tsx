import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";

import { ChoiceChip, DaysChip } from "../../components/Chips";
import { type FilterParams, MEDIA, ORIENTATIONS } from "./listing";

/** Filters for the type, the orientation and the days; children are more filters. */
export function FilterChips<T extends FilterParams>({
  params,
  onChange,
  children,
}: {
  params: T;
  onChange: (next: T) => void;
  children?: ReactNode;
}) {
  const { t } = useTranslation();
  return (
    <fieldset className="flex flex-wrap gap-2">
      <legend className="sr-only">{t("search.filters")}</legend>
      <ChoiceChip
        label={t("search.mediaLabel")}
        value={params.media}
        choices={MEDIA.map((value) => ({ value, label: t(`search.media.${value}`) }))}
        onChange={(media) => {
          onChange({ ...params, media });
        }}
      />
      <ChoiceChip
        label={t("search.orientationLabel")}
        value={params.orientation}
        choices={ORIENTATIONS.map((value) => ({ value, label: t(`search.orientation.${value}`) }))}
        onChange={(orientation) => {
          onChange({ ...params, orientation });
        }}
      />
      <DaysChip
        from={params.from}
        to={params.to}
        onChange={({ from, to }) => {
          onChange({ ...params, from, to });
        }}
      />
      {children}
    </fieldset>
  );
}
