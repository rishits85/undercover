import { auth } from "./auth";

export type Status =
  | "waiting"
  | "in_progress"
  | "waiting_for_sign_off"
  | "decided"
  | "failed"
  | "needs_handler";
export type RunStatus = "running" | "finished" | "stopped";
export type LabelledSet = "evaluation" | "held_out";
export type DecisionKind = "approve" | "decline" | "refer";
export type StepKind = "tool_call" | "tool_result" | "message";

export interface ClaimSummary {
  claim_id: string;
  customer_name: string;
  claim_type: string;
  summary: string;
  amount_claimed: number;
  submitted_on: string;
  status: Status;
  decision: DecisionKind | null;
  payout: number | null;
  failure: string | null;
  sent_back: boolean;
  worked_by: string | null;
}

export interface Item {
  description: string;
  category: string;
  amount: number;
}

export interface ClaimDocument {
  name: string;
  type: string;
  content: string;
}

export interface Decision {
  decision: DecisionKind;
  payout: number;
  section: string;
  reason: string;
  decided_at: string;
  signed_off_by: string | null;
  signed_off_at: string | null;
}

export interface Payment {
  amount: number;
  paid_at: string;
  signed_off_by: string | null;
  signed_off_at: string | null;
}

export interface EarlierDecision extends Decision {
  payment: Payment | null;
}

export interface Feedback {
  handler_id: string;
  handler_name: string;
  text: string;
  created_at: string;
}

export interface Read {
  thread_id: string;
  document: "wording" | "manual";
  number: number;
  title: string;
  read_at: string;
}

export interface RunClaim {
  claim_id: string;
  summary: string;
  status: Status;
  decision: DecisionKind | null;
  payout: number | null;
  agent: number | null;
  started_at: string | null;
  seconds: number;
  cost: number;
}

export interface Run {
  run_id: number;
  kind: "dispatch" | "evaluation";
  version: number;
  concurrency: number;
  model: string;
  reasoning_effort: string;
  labelled_set: LabelledSet | null;
  tiny: boolean;
  status: RunStatus;
  started_at: string;
  finished_at: string | null;
  summary: string | null;
  cost: number;
  seconds: number;
  claims: RunClaim[];
}

export interface Measures {
  grade: number | null;
  decision_accuracy: number;
  accuracy: number;
  cost_of_mistakes: number;
  straight_through: number;
  cost_per_claim: number;
  seconds_per_claim: number;
  run_seconds: number;
}

export interface EvaluationClaim {
  claim_id: string;
  copy_of: string;
  summary: string;
  status: Status;
  handler_decision: DecisionKind;
  handler_payout: number;
  agent_decision: DecisionKind;
  agent_payout: number;
  reason: string | null;
  right: boolean;
  mistake_cost: number;
  cost: number;
  seconds: number;
  grade: number | null;
  letter: string | null;
  same_grounds: number | null;
  same_section: number | null;
}

export interface Evaluation {
  run: Run;
  measures: Measures;
  judge_cost: number;
  claims: EvaluationClaim[];
}

export interface Claim {
  claim_id: string;
  policy_id: string;
  customer_id: string;
  customer_name: string;
  claim_type: string;
  submitted_on: string;
  incident_date: string;
  incident_location: string;
  summary: string;
  story: string;
  items: Item[];
  amount_claimed: number;
  documents: ClaimDocument[];
  status: Status;
  failure: string | null;
  sent_back: boolean;
  evaluation_id: number | null;
  copy_of: string | null;
  thread_id: string | null;
  decision: Decision | null;
  payment: Payment | null;
  amount_paid: number;
  earlier_decisions: EarlierDecision[];
  feedback: Feedback[];
  reads: Read[];
  cost: number;
  seconds: number;
}

export interface Policy {
  policy_id: string;
  customer_id: string;
  plan: string;
  add_ons: string[];
  purchased_on: string;
  sold_through: string;
  trip: {
    destination: string;
    departs_on: string;
    returns_on: string;
    trip_cost: number;
  };
  travelers: string[];
  status: string;
}

export interface PreviousClaim {
  claim_id: string;
  filed_on: string;
  incident_date: string;
  claim_type: string;
  summary: string;
  outcome: string;
  amount_paid: number;
}

export interface Handler {
  handler_id: string;
  name: string;
  role: string;
  email: string;
  can_approve_over_limit: boolean;
}

export interface SignedInHandler {
  handler: Handler;
  approval_limit: number;
}

export interface Step {
  step_id: number;
  thread_id: string;
  kind: StepKind;
  content: string;
  created_at: string;
}

export interface Configuration {
  version: number;
  instructions: string;
  model: string;
  reasoning_effort: string;
}

export type VersionStatus = "kept" | "on_trial" | "rolled_back" | "stopped";

export interface Scores {
  runs: number;
  decision_accuracy: number;
  accuracy: number;
  grade: number | null;
  cost_of_mistakes: number;
  straight_through: number;
  cost_per_claim: number;
  seconds_per_claim: number;
}

export interface VersionScores {
  evaluation: Scores | null;
  held_out: Scores | null;
}

export interface DiffLine {
  kind: "added" | "removed" | "same" | "gap";
  text: string;
}

export interface ConfigurationVersion extends Configuration {
  what_changed: string;
  reason: string;
  proposed_by: string;
  approved_by: string;
  approved_at: string;
  round_id: number | null;
  base_version: number | null;
  status: VersionStatus;
  current: boolean;
  scores: VersionScores;
  diff: DiffLine[];
}

export type RoundStage =
  | "first_evaluations"
  | "improving"
  | "waiting_for_change"
  | "evaluating"
  | "verdict"
  | "waiting_for_recipe"
  | "finished"
  | "stopped";

export type ProposalStatus =
  "waiting" | "approved" | "rejected" | "refused" | "withdrawn";

export interface Proposal {
  proposal_id: number;
  round_id: number;
  kind: "change" | "recipe";
  status: ProposalStatus;
  reason: string;
  instructions: string | null;
  model: string | null;
  reasoning_effort: string | null;
  recipe: string | null;
  model_before: string | null;
  effort_before: string | null;
  diff: DiffLine[];
  proposed_at: string;
  decided_by: string | null;
  decided_at: string | null;
  message: string | null;
}

export interface Round {
  round_id: number;
  thread_id: string;
  recipe_version: number;
  settings: Settings;
  base_version: number;
  stage: RoundStage;
  progress: number;
  version_tried: number | null;
  reason: string | null;
  held_out_before: Scores | null;
  held_out_after: Scores | null;
  verdict: "kept" | "rolled_back" | null;
  why: string | null;
  started_by: string;
  started_at: string;
  finished_at: string | null;
  stopped_by: string | null;
  cost: number;
  spending_left: number;
  evaluations_needed: Record<string, number>;
  evaluations: number[];
  proposals: Proposal[];
}

export interface RecipeVersion {
  version: number;
  text: string;
  reason: string;
  approved_by: string;
  approved_at: string;
  round_id: number | null;
  current: boolean;
  diff: DiffLine[];
}

export interface Margins {
  accuracy: number;
  grade: number;
  cost_per_claim: number;
  seconds_per_claim: number;
}

export interface SettingsValues {
  approval_limit: number;
  objectives: { accuracy: number; grade: number };
  noise: Margins;
  tolerance: Margins;
  round_spending_limit: number;
  improver_concurrency: number;
}

export interface Settings extends SettingsValues {
  settings_id: number;
  changed_by: string;
  changed_at: string;
}

export interface AllowedModel {
  model: string;
  reasoning_efforts: string[];
  input_price: number;
  output_price: number;
}

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

// Every request carries the signed-in handler's token, which the backend checks
// on every action.
async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const token = await auth.accessToken();
  const headers = new Headers(init.headers);
  if (token) headers.set("Authorization", `Bearer ${token}`);
  const response = await fetch(path, { ...init, headers });
  if (!response.ok) {
    const body = (await response.json()) as { detail?: unknown };
    const detail =
      typeof body.detail === "string" ? body.detail : "The request failed";
    throw new ApiError(response.status, detail);
  }
  return (await response.json()) as T;
}

function send<T>(method: "POST" | "PUT", path: string, body?: object) {
  if (body === undefined) return request<T>(path, { method });
  return request<T>(path, {
    method,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

const post = <T>(path: string, body?: object) => send<T>("POST", path, body);

const claimPath = (claimId: string) =>
  `/api/claims/${encodeURIComponent(claimId)}`;

export const api = {
  listClaims: () => request<ClaimSummary[]>("/api/claims"),
  getClaim: (claimId: string) => request<Claim>(claimPath(claimId)),
  listSteps: (claimId: string) =>
    request<Step[]>(`${claimPath(claimId)}/steps`),
  getPolicy: (policyId: string) =>
    request<Policy>(`/api/policies/${encodeURIComponent(policyId)}`),
  getClaimHistory: (customerId: string) =>
    request<PreviousClaim[]>(
      `/api/customers/${encodeURIComponent(customerId)}/claims`,
    ),
  getConfiguration: () => request<Configuration>("/api/configuration"),
  listConfigurationVersions: () =>
    request<ConfigurationVersion[]>("/api/configuration/versions"),
  getSettings: () => request<Settings>("/api/settings"),
  listSettingsChanges: () => request<Settings[]>("/api/settings/changes"),
  updateSettings: (values: SettingsValues) =>
    send<Settings>("PUT", "/api/settings", values),
  listModels: () => request<AllowedModel[]>("/api/models"),
  listRounds: () => request<Round[]>("/api/rounds"),
  listRecipes: () => request<RecipeVersion[]>("/api/recipes"),
  startRound: () => post<{ status: string }>("/api/round-requests"),
  stopRound: (roundId: number) =>
    post<Round>(`/api/rounds/${String(roundId)}/stop`),
  decideProposal: (
    proposalId: number,
    decision: "approve" | "reject",
    message: string,
  ) =>
    post<{ status: string }>(`/api/proposals/${String(proposalId)}/decision`, {
      decision,
      message,
    }),
  getLatestDispatch: () =>
    request<Run>("/api/dispatches/latest").catch((error: unknown) => {
      if (error instanceof ApiError && error.status === 404) return null;
      throw error;
    }),
  startDispatch: (concurrency: number) =>
    post<{ status: string }>("/api/dispatch-requests", { concurrency }),
  startEvaluation: (
    labelledSet: LabelledSet,
    tiny: boolean,
    concurrency: number,
  ) =>
    post<{ status: string }>("/api/evaluation-requests", {
      labelled_set: labelledSet,
      tiny,
      concurrency,
    }),
  listEvaluations: () => request<Evaluation[]>("/api/evaluations"),
  getEvaluation: (runId: string) =>
    request<Evaluation>(`/api/evaluations/${encodeURIComponent(runId)}`),
  getSignedInHandler: () => request<SignedInHandler>("/api/me"),
  signOff: (claimId: string) => post<Claim>(`${claimPath(claimId)}/sign-off`),
  rerun: (claimId: string, feedback: string) =>
    post<Claim>(`${claimPath(claimId)}/rerun`, { feedback }),
};
