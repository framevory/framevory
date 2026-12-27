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
      <PageHeader title={t("settings.appearance")} />
      <Card title={t("settings.theme")}>
        <fieldset className="space-y-3">
          <legend className="text-sm text-muted">{t("settings.themeHint")}</legend>
          <div className="grid gap-3 sm:grid-cols-3">
            {THEMES.map((choice) => {
              const Icon = ICONS[choice];
              return (
                <label
                  key={choice}
                  className="flex cursor-pointer items-center gap-3 rounded-lg p-3 text-sm font-medium text-body ring-1 ring-line-strong has-checked:text-ink has-checked:ring-2 has-checked:ring-ink has-focus-visible:outline-2 has-focus-visible:outline-offset-4 has-focus-visible:outline-focus"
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
