import { Monitor, Moon, Sun } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { Card, PageHeader } from "../../components/ui";
import { readTheme, saveTheme, type ThemeChoice, THEMES } from "../../lib/theme";

const ICONS = {
  system: Monitor,
  light: Sun,
  dark: Moon,
};

/** Settings of this device, such as the color theme. */
export function SettingsPage() {
  const { t } = useTranslation();
  const [theme, setTheme] = useState<ThemeChoice>(readTheme);
  return (
    <>
      <PageHeader title={t("nav.settings")} />
      <Card title={t("settings.appearance")}>
        <fieldset className="space-y-3">
          <legend className="text-sm text-neutral-600 dark:text-neutral-300">
            {t("settings.themeHint")}
          </legend>
          <div className="grid gap-3 sm:grid-cols-3">
            {THEMES.map((choice) => {
              const Icon = ICONS[choice];
              return (
                <label
                  key={choice}
                  className="flex cursor-pointer items-center gap-3 rounded-md p-3 text-sm ring-1 ring-neutral-300 has-[:checked]:ring-2 has-[:checked]:ring-indigo-600 has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-indigo-600 dark:ring-neutral-700"
                >
                  <input
                    type="radio"
                    name="theme"
                    value={choice}
                    className="sr-only"
                    checked={theme === choice}
                    onChange={() => {
                      setTheme(choice);
                      saveTheme(choice);
                    }}
                  />
                  <Icon aria-hidden className="size-4" />
                  {t(`settings.themes.${choice}`)}
                </label>
              );
            })}
          </div>
        </fieldset>
      </Card>
    </>
  );
}
