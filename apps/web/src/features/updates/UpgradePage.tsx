import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { Check, LoaderCircle } from "lucide-react";
import { useEffect } from "react";
import { useTranslation } from "react-i18next";

import { Logo } from "../../components/Logo";
import { Alert, buttonClass, Spinner } from "../../components/ui";
import { ApiProblem } from "../../lib/api/client";
import { FailureText } from "./FailureText";
import {
  ACTIVE_POLL_MS,
  isActive,
  loadUpdates,
  UPDATES_KEY,
  type UpdateState,
  type UpdateStep,
} from "./updates";

const PROGRESS_FILE = "/update-progress.json";
const OPEN_DELAY_MS = 1_200;

const STEPS = ["verify", "images", "backup", "start", "done"] as const;
const POSITIONS: Partial<Record<UpdateStep, number>> = {
  request: 0,
  fetch: 0,
  verify: 0,
  images: 1,
  backup: 2,
  start: 3,
  done: 4,
};

interface Progress {
  state: UpdateState;
  step: UpdateStep;
}

interface Upgrade extends Progress {
  from?: string;
  to?: string;
}

/** Read the step from the web server, which answers while Framevory is stopped. */
async function loadProgress({ signal }: { signal: AbortSignal }): Promise<Progress> {
  const address = new URL(PROGRESS_FILE, globalThis.location.origin);
  const response = await fetch(address, { cache: "no-store", signal });
  if (!response.ok) throw new Error(`No progress (${String(response.status)})`);
  return (await response.json()) as Progress;
}

/** Follow the newest update through the API and, while the API is stopped, the web server. */
function useUpgrade() {
  const poll = { retry: false, refetchInterval: ACTIVE_POLL_MS, refetchIntervalInBackground: true };
  const updates = useQuery({ queryKey: UPDATES_KEY, queryFn: loadUpdates, ...poll });
  const progress = useQuery({
    queryKey: ["update-progress"],
    queryFn: loadProgress,
    enabled: updates.isError,
    ...poll,
  });
  const run = updates.data?.history[0];
  const known = run && {
    state: run.state,
    step: run.step,
    from: run.from_version,
    to: run.to_version,
  };
  const live = updates.isError && progress.data;
  const upgrade: Upgrade | undefined = live ? { ...known, ...live } : known;
  const { error } = updates;
  return {
    upgrade,
    pending: updates.isPending || (updates.isError && progress.isPending),
    answers: error === null || (error instanceof ApiProblem && error.status < 500),
  };
}

/** One step with a mark for done, running or waiting. */
function Step({ step, position }: { step: (typeof STEPS)[number]; position: number }) {
  const { t } = useTranslation();
  const index = STEPS.indexOf(step);
  const mark = "flex size-6 shrink-0 items-center justify-center rounded-full";
  if (index < position) {
    return (
      <li className="flex gap-3.5 py-2">
        <span className={`${mark} bg-teal text-teal-ink`}>
          <Check aria-hidden className="size-3.5" />
        </span>
        <span>
          {t(`updates.steps.${step}.done`)} <span className="sr-only">{t("updates.stepDone")}</span>
        </span>
      </li>
    );
  }
  if (index === position) {
    return (
      <li className="flex gap-3.5 py-2" aria-current="step">
        <span className={`${mark} bg-info text-info-ink`}>
          <LoaderCircle aria-hidden className="size-3.5 motion-safe:animate-spin" />
        </span>
        <span>
          <span className="font-semibold text-ink">{t(`updates.steps.${step}.now`)}</span>
          <span className="block text-xs text-muted">{t(`updates.steps.${step}.hint`)}</span>
        </span>
      </li>
    );
  }
  return (
    <li className="flex gap-3.5 py-2 text-muted">
      <span className={`${mark} border border-line-strong`} />
      {t(`updates.steps.${step}.done`)}
    </li>
  );
}

/** What the page shows for the state of the newest update. */
function UpgradeStatus({ upgrade, finished }: { upgrade: Upgrade; finished: boolean }) {
  const { t } = useTranslation();
  const { state, step, from } = upgrade;
  if (state === "failed") {
    return (
      <div className="mt-5 space-y-5">
        <Alert>
          <FailureText step={step} from={from} />
        </Alert>
        <Link to="/admin/updates" className={buttonClass("secondary")}>
          {t("updates.open")}
        </Link>
      </div>
    );
  }
  if (step === "return") {
    return (
      <div className="mt-5">
        <Alert tone="warning">{t("updates.returning")}</Alert>
      </div>
    );
  }
  const position = finished ? STEPS.length : (POSITIONS[step] ?? 0);
  return (
    <>
      <p className="mt-1 text-sm text-muted">{t("updates.progressIntro")}</p>
      <ol className="mt-4 text-sm">
        {STEPS.map((item) => (
          <Step key={item} step={item} position={position} />
        ))}
      </ol>
    </>
  );
}

/** Page that follows an update, also while Framevory is stopped, and opens the new version. */
export function UpgradePage() {
  const { t } = useTranslation();
  const { upgrade, pending, answers } = useUpgrade();
  const finished = answers && upgrade?.state === "succeeded";
  useEffect(() => {
    if (!finished) return;
    const timer = setTimeout(() => {
      globalThis.location.assign("/");
    }, OPEN_DELAY_MS);
    return () => {
      clearTimeout(timer);
    };
  }, [finished]);
  const to = upgrade?.to;
  let title = t("updates.dialogTitle");
  if (to) title = t("updates.progressTitle", { version: to });
  return (
    <main className="flex min-h-screen items-center justify-center bg-ground p-4">
      <div className="w-full max-w-130 rounded-2xl border border-line bg-panel p-6 sm:p-8">
        <p className="mb-5 flex items-center gap-2.5 font-semibold text-ink">
          <Logo />
          {t("app.name")}
        </p>
        <h1 className="text-setup text-ink">{title}</h1>
        {pending && !upgrade && <Spinner label={t("common.loading")} />}
        {upgrade && <UpgradeStatus upgrade={upgrade} finished={finished} />}
        {!pending && !upgrade && (
          <div className="mt-4 space-y-5 text-sm text-muted">
            <p>{t("updates.noRun")}</p>
            <Link to="/" className={buttonClass("secondary")}>
              {t("updates.openFramevory")}
            </Link>
          </div>
        )}
        <p role="status" className="sr-only">
          {upgrade && isActive(upgrade.state) && upgrade.step !== "return"
            ? t(`updates.steps.${STEPS[POSITIONS[upgrade.step] ?? 0] ?? "verify"}.now`)
            : ""}
        </p>
      </div>
    </main>
  );
}
