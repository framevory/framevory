import { Check } from "lucide-react";
import { useTranslation } from "react-i18next";

import type { Schemas } from "../../lib/api/client";

export type CollectionColor = Schemas["CollectionColor"];

export const COLORS: readonly CollectionColor[] = [
  "blue",
  "clay",
  "teal",
  "violet",
  "pink",
  "sand",
];

const MARKS: Record<CollectionColor, string> = {
  blue: "bg-blue-mark",
  clay: "bg-clay-mark",
  teal: "bg-teal-mark",
  violet: "bg-violet-mark",
  pink: "bg-pink-mark",
  sand: "bg-sand-mark",
};

const TINTS: Record<CollectionColor, string> = {
  blue: "bg-blue text-blue-ink",
  clay: "bg-clay text-clay-ink",
  teal: "bg-teal text-teal-ink",
  violet: "bg-violet text-violet-ink",
  pink: "bg-pink text-pink-ink",
  sand: "bg-sand text-sand-ink",
};

/** Return the classes of a label in the color of a collection. */
export function tintClass(color: CollectionColor): string {
  return TINTS[color];
}

/** Return the color that the fewest collections use, for a new one. */
export function leastUsedColor(used: readonly { color: CollectionColor }[]): CollectionColor {
  const count = (color: CollectionColor) => used.filter((item) => item.color === color).length;
  return COLORS.reduce((best, color) => (count(color) < count(best) ? color : best));
}

/** Small square in the color of a collection; the name stands beside it. */
export function ColorMark({
  color,
  className = "",
}: {
  color: CollectionColor;
  className?: string;
}) {
  return (
    <span
      aria-hidden
      className={`inline-block size-2.5 shrink-0 rounded-[3px] ${MARKS[color]} ${className}`}
    />
  );
}

const MARKS_PER_FILE = 3;

/** Squares for the collections of a file, with their names for screen readers and the pointer. */
export function CollectionMarks({
  collections,
}: {
  collections: readonly Schemas["CollectionRef"][];
}) {
  const { t } = useTranslation();
  if (collections.length === 0) return null;
  const names = collections.map((collection) => collection.name).join(", ");
  return (
    <span
      title={names}
      className="relative z-10 flex h-[1.3125rem] shrink-0 items-center gap-1"
      data-testid="collection-marks"
    >
      <span className="sr-only">{t("collections.inside", { names })}</span>
      {collections.slice(0, MARKS_PER_FILE).map((collection) => (
        <ColorMark key={collection.id} color={collection.color} />
      ))}
    </span>
  );
}

/** Six colors to select from. */
export function ColorPicker({
  value,
  onChange,
}: {
  value: CollectionColor;
  onChange: (color: CollectionColor) => void;
}) {
  const { t } = useTranslation();
  return (
    <fieldset className="space-y-1.5">
      <legend className="text-sm font-medium text-ink">{t("collections.color")}</legend>
      <div className="flex flex-wrap gap-2">
        {COLORS.map((color) => (
          <label
            key={color}
            title={t(`collections.colors.${color}`)}
            className={`flex size-9 items-center justify-center rounded-lg outline-offset-2 outline-ink has-checked:outline-2 has-focus-visible:outline-2 has-focus-visible:outline-focus ${TINTS[color]}`}
          >
            <input
              type="radio"
              name="collection-color"
              className="sr-only"
              aria-label={t(`collections.colors.${color}`)}
              checked={color === value}
              onChange={() => {
                onChange(color);
              }}
            />
            {color === value ? (
              <Check aria-hidden className="size-4" />
            ) : (
              <ColorMark color={color} />
            )}
          </label>
        ))}
      </div>
    </fieldset>
  );
}
