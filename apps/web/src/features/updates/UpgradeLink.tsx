import { Link } from "@tanstack/react-router";
import { Download, LoaderCircle } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { UpgradeDialog } from "./UpgradeDialog";
import { useUpdates } from "./updates";

const BOX =
  "mb-2 flex min-h-9.5 w-full items-center gap-2.5 rounded-lg bg-info px-2.5 py-1 text-left text-sm font-medium text-info-ink hover:underline";
const ICON = "size-4 shrink-0";

/** Entry of the sidebar for a new version; it shows for instance admins only. */
export function UpgradeLink({ onNavigate }: { onNavigate?: () => void }) {
  const { t } = useTranslation();
  const [confirming, setConfirming] = useState(false);
  const updates = useUpdates().data;
  if (updates?.active) {
    return (
      <Link to="/upgrade" className={BOX} onClick={onNavigate}>
        <LoaderCircle aria-hidden className={`${ICON} motion-safe:animate-spin`} />
        {t("updates.running")}
      </Link>
    );
  }
  if (!updates?.available) return null;
  const { version } = updates.available;
  const content = (
    <>
      <Download aria-hidden className={ICON} />
      <span className="flex-1">{t("updates.upgrade")}</span>{" "}
      <span className="truncate text-xs font-normal">{version}</span>
    </>
  );
  if (!updates.button) {
    return (
      <Link to="/admin/updates" className={BOX} onClick={onNavigate}>
        {content}
      </Link>
    );
  }
  return (
    <>
      <button
        type="button"
        className={BOX}
        onClick={() => {
          setConfirming(true);
        }}
      >
        {content}
      </button>
      {confirming && (
        <UpgradeDialog
          updates={updates}
          release={updates.available}
          onClose={() => {
            setConfirming(false);
          }}
        />
      )}
    </>
  );
}
