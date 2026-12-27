import { useTranslation } from "react-i18next";

import { State, type StateTone } from "../../components/State";
import type { Asset } from "./assets";

const TONES: Record<Asset["status"], StateTone> = {
  ready: "ok",
  pending: "busy",
  failed: "danger",
  missing: "warning",
  deleted: "off",
};

/** State of an asset in words, such as Processing or Failed. */
export function AssetState({ asset }: { asset: Pick<Asset, "status"> }) {
  const { t } = useTranslation();
  return <State tone={TONES[asset.status]}>{t(`library.statuses.${asset.status}`)}</State>;
}
