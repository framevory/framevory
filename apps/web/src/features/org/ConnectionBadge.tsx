import { useTranslation } from "react-i18next";

/** Say in words and color whether a storage or a service is connected. */
export function ConnectionBadge({ connected }: { connected: boolean }) {
  const { t } = useTranslation();
  const color = connected
    ? "bg-green-100 text-green-800 dark:bg-green-950 dark:text-green-200"
    : "bg-neutral-100 text-neutral-700 dark:bg-neutral-800 dark:text-neutral-300";
  return (
    <span className={`rounded-full px-2 py-0.5 text-xs font-medium ${color}`}>
      {t(connected ? "sources.connected" : "sources.disconnected")}
    </span>
  );
}
