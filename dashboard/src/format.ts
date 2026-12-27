import type {
  DecisionKind,
  LabelledSet,
  ProposalStatus,
  RoundStage,
  RunStatus,
  Status,
  VersionStatus,
} from "./api";

const dollars = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
});

const day = new Intl.DateTimeFormat("en-US", {
  month: "short",
  day: "numeric",
  year: "numeric",
  timeZone: "UTC",
});

const clock = new Intl.DateTimeFormat("en-US", {
  hour: "numeric",
  minute: "2-digit",
  second: "2-digit",
});

const dayAndClock = new Intl.DateTimeFormat("en-US", {
  month: "short",
  day: "numeric",
  year: "numeric",
  hour: "numeric",
  minute: "2-digit",
});

// A moment such as a change or an approval, with its day: Dec 27, 2026, 10:00 AM.
export function when(isoTime: string): string {
  return dayAndClock.format(new Date(isoTime));
}

export function money(amount: number): string {
  return dollars.format(amount);
}

export function date(isoDate: string): string {
  return day.format(new Date(`${isoDate}T00:00:00Z`));
}

export function time(isoTime: string): string {
  return clock.format(new Date(isoTime));
}

export function label(code: string): string {
  const words = code.replaceAll("_", " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}

export const statusLabels: Record<Status, string> = {
  waiting: "Waiting",
  in_progress: "In progress",
  waiting_for_sign_off: "Waiting for sign-off",
  decided: "Decided",
  failed: "Failed",
  needs_handler: "Needs a handler",
};

export const runLabels: Record<RunStatus, string> = {
  running: "Running",
  finished: "Finished",
  stopped: "Stopped",
};

const modelDollars = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
  minimumFractionDigits: 4,
  maximumFractionDigits: 4,
});

export function modelCost(amount: number): string {
  return modelDollars.format(amount);
}

export function share(fraction: number): string {
  return `${String(Math.round(fraction * 100))}%`;
}

export const setLabels: Record<LabelledSet, string> = {
  evaluation: "Evaluation set",
  held_out: "Held-out set",
};

export function duration(seconds: number): string {
  const whole = Math.round(seconds);
  const minutes = Math.floor(whole / 60);
  if (minutes === 0) return `${String(whole)}s`;
  return `${String(minutes)}m ${String(whole % 60)}s`;
}

export const decisionLabels: Record<DecisionKind, string> = {
  approve: "Approved",
  decline: "Declined",
  refer: "Referred",
};

const addOnNames: Record<string, string> = {
  adventure_sports: "Adventure Sports",
  pre_existing_waiver: "Pre-Existing Condition Waiver",
  electronics_plus: "Electronics Plus",
};

export function addOnName(code: string): string {
  return addOnNames[code] ?? label(code);
}

export const versionLabels: Record<VersionStatus, string> = {
  kept: "Kept",
  on_trial: "On trial",
  rolled_back: "Rolled back",
  stopped: "Stopped",
};

// The judge's average or score, from 0 (F) to 3 (A), or "Not graded".
export function grade(score: number | null): string {
  return score === null ? "Not graded" : score.toFixed(2);
}

// One of the judge's checks, a probability, read as yes or no.
export function check(probability: number | null): string {
  if (probability === null) return "";
  return probability >= 0.5 ? "Yes" : "No";
}

export const stageLabels: Record<RoundStage, string> = {
  first_evaluations: "First evaluations",
  improving: "Improver working",
  waiting_for_change: "Change waiting for approval",
  evaluating: "Evaluations",
  verdict: "Verdict",
  waiting_for_recipe: "Recipe waiting for approval",
  finished: "Finished",
  stopped: "Stopped",
};

export const proposalLabels: Record<ProposalStatus, string> = {
  waiting: "Waiting",
  approved: "Approved",
  rejected: "Rejected",
  refused: "Refused",
  withdrawn: "Withdrawn",
};
