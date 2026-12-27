import { useTranslation } from "react-i18next";

import { State, type StateTone } from "../../components/State";

const TONES: Partial<Record<string, StateTone>> = {
  pending: "off",
  running: "busy",
  retry_wait: "warning",
  succeeded: "ok",
  failed: "danger",
  cancelled: "off",
};

/** State of a background job, with the reason when it did not finish. */
export function JobState({ job }: { job: { state: string; error_code: string | null } }) {
  const { t } = useTranslation();
  return (
    <>
      <State tone={TONES[job.state] ?? "off"}>{t(`jobs.states.${job.state}`)}</State>
      {job.error_code && (
        <span className="mt-0.5 block text-xs text-muted">
          {t(`errors.${job.error_code}`, { defaultValue: job.error_code })}
        </span>
      )}
    </>
  );
}
