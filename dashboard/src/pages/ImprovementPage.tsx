import { useState } from "react";
import { type RecipeVersion, type Round, type Scores, api } from "../api";
import { ConfirmDialog } from "../components/ConfirmDialog";
import { DiffView } from "../components/DiffView";
import { Message } from "../components/Message";
import { PageHeader } from "../components/PageHeader";
import { ProposalPanel } from "../components/ProposalPanel";
import { StageTracker } from "../components/StageTracker";
import { VersionChart } from "../components/VersionChart";
import {
  grade,
  modelCost,
  money,
  proposalLabels,
  share,
  when,
} from "../format";
import { useSignedIn } from "../signedIn";
import { REFRESH_MS, useLoad } from "../useLoad";

const CLOSED: Round["stage"][] = ["finished", "stopped"];

// The improver: a handler starts a round, approves or rejects what it proposes,
// and follows it as it happens. Code keeps or rolls back each version it tries.
export function ImprovementPage() {
  const rounds = useLoad(api.listRounds, REFRESH_MS);
  const recipes = useLoad(api.listRecipes, REFRESH_MS);
  const open = rounds.data?.find((round) => !CLOSED.includes(round.stage));

  return (
    <>
      <PageHeader
        title="Improvement"
        description="The improver reads how the claim agent did on the evaluation set, proposes a change and evaluates it once a handler approves. Code keeps the new version only if it meets the objectives and does better on the held-out set, which the improver sees only as scores."
      />
      {rounds.data ? (
        <>
          <OpenRound round={open} onChanged={rounds.reload} />
          <section className="panel" aria-labelledby="chart-title">
            <h2 id="chart-title">Held-out accuracy and grade by version</h2>
            <VersionChart rounds={rounds.data} />
          </section>
          <section
            className="panel table-scroll"
            aria-labelledby="rounds-title"
          >
            <h2 id="rounds-title">Rounds</h2>
            <RoundTable rounds={rounds.data} />
          </section>
        </>
      ) : (
        <section className="panel">
          <Message error={rounds.error} />
        </section>
      )}
      <section className="panel" aria-labelledby="recipes-title">
        <h2 id="recipes-title">The improver&apos;s recipe</h2>
        {recipes.data ? (
          <RecipeList recipes={recipes.data} />
        ) : (
          <Message error={recipes.error} />
        )}
      </section>
    </>
  );
}

function OpenRound({
  round,
  onChanged,
}: Readonly<{ round?: Round; onChanged: () => void }>) {
  const { handler, approval_limit } = useSignedIn();
  const [confirming, setConfirming] = useState(false);
  const [error, setError] = useState<string>();
  const [sending, setSending] = useState(false);
  const canAct = handler.can_approve_over_limit;
  const waiting = round?.proposals.find((p) => p.status === "waiting");

  function act() {
    setConfirming(false);
    setSending(true);
    setError(undefined);
    const action = round ? api.stopRound(round.round_id) : api.startRound();
    action.then(
      () => {
        setSending(false);
        onChanged();
      },
      (failure: unknown) => {
        setError(failure instanceof Error ? failure.message : "That failed");
        setSending(false);
      },
    );
  }

  return (
    <>
      <section className="panel" aria-labelledby="open-title">
        <div className="panel-heading">
          <h2 id="open-title">
            {round ? `Round ${String(round.round_id)}` : "No round is open"}
          </h2>
          {canAct && (
            <button
              type="button"
              className={round ? "danger" : undefined}
              disabled={sending}
              onClick={() => {
                setConfirming(true);
              }}
            >
              {round ? "Stop round" : "Start a round"}
            </button>
          )}
        </div>
        {round ? (
          <>
            <p className="muted small">
              Started by {round.started_by}, {when(round.started_at)}. Improving
              version {round.base_version} with recipe {round.recipe_version}.
              Spent <span className="mono">{modelCost(round.cost)}</span> of{" "}
              <span className="mono">
                {money(round.settings.round_spending_limit)}
              </span>
              .
            </p>
            <StageTracker round={round} />
          </>
        ) : (
          <p className="muted">
            Start a round to have the improver look for a better version of the
            claim agent. It stops to ask before it changes anything.
          </p>
        )}
        {!canAct && (
          <p className="notice" role="note">
            {handler.name} can&apos;t sign off payouts over{" "}
            {money(approval_limit)}, so can&apos;t start or stop a round. A
            senior handler can.
          </p>
        )}
        {error && (
          <p className="form-error" role="alert">
            {error}
          </p>
        )}
        {confirming && (
          <ConfirmDialog
            title={round ? "Stop this round?" : "Start a round?"}
            confirmLabel={round ? "Stop round" : "Start a round"}
            onConfirm={act}
            onCancel={() => {
              setConfirming(false);
            }}
          >
            <p>
              {round
                ? "A round stopped before its verdict leaves the current version as it is. One stopped after its verdict keeps it."
                : "The round works to today's settings, within its spending limit."}
            </p>
          </ConfirmDialog>
        )}
      </section>
      {waiting && (
        <ProposalPanel
          key={waiting.proposal_id}
          proposal={waiting}
          onDecided={onChanged}
        />
      )}
    </>
  );
}

function scores(before: Scores | null, after: Scores | null) {
  const show = (s: Scores | null, pick: (s: Scores) => string) =>
    s ? pick(s) : "–";
  return {
    accuracy: `${show(before, (s) => share(s.accuracy))} → ${show(after, (s) => share(s.accuracy))}`,
    grade: `${show(before, (s) => grade(s.grade))} → ${show(after, (s) => grade(s.grade))}`,
  };
}

function RoundTable({ rounds }: Readonly<{ rounds: Round[] }>) {
  if (rounds.length === 0)
    return <p className="muted">No round has run yet. Start one above.</p>;
  return (
    <table className="table">
      <thead>
        <tr>
          <th className="num">Round</th>
          <th>Started</th>
          <th className="num">Recipe</th>
          <th className="num">Version tried</th>
          <th>Improver&apos;s reason</th>
          <th className="num">Held-out accuracy</th>
          <th className="num">Held-out grade</th>
          <th>Verdict</th>
          <th>Decisions</th>
          <th className="num">Cost</th>
        </tr>
      </thead>
      <tbody>
        {rounds.map((round) => {
          const shown = scores(round.held_out_before, round.held_out_after);
          return (
            <tr key={round.round_id}>
              <td className="num mono">{round.round_id}</td>
              <td className="nowrap">
                {when(round.started_at)}
                <div className="muted small">{round.started_by}</div>
              </td>
              <td className="num mono">{round.recipe_version}</td>
              <td className="num mono">{round.version_tried ?? "–"}</td>
              <td className="small">{round.reason ?? "–"}</td>
              <td className="num mono nowrap">{shown.accuracy}</td>
              <td className="num mono nowrap">{shown.grade}</td>
              <td>
                <Verdict round={round} />
              </td>
              <td className="small">
                <ul className="plain-list">
                  {round.proposals.map((p) => (
                    <li key={p.proposal_id}>
                      {p.kind === "change" ? "Change" : "Recipe"}:{" "}
                      {proposalLabels[p.status]}
                      {p.decided_by && ` by ${p.decided_by}`}
                      {p.message && (
                        <span className="muted"> ({p.message})</span>
                      )}
                    </li>
                  ))}
                </ul>
              </td>
              <td className="num mono">{modelCost(round.cost)}</td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}

function Verdict({ round }: Readonly<{ round: Round }>) {
  if (round.verdict === null)
    return (
      <span className={`chip round-${round.stage}`}>
        {round.stage === "stopped" ? "Stopped" : "No verdict yet"}
      </span>
    );
  return (
    <>
      <span className={`chip verdict-${round.verdict}`}>
        {round.verdict === "kept" ? "Kept" : "Rolled back"}
      </span>
      <div className="muted small">{round.why}</div>
    </>
  );
}

function RecipeList({ recipes }: Readonly<{ recipes: RecipeVersion[] }>) {
  return (
    <div className="recipe-list">
      {recipes.map((recipe) => (
        <details key={recipe.version} open={recipe.current}>
          <summary>
            <span className="mono">Recipe {recipe.version}</span>
            {recipe.current && (
              <span className="chip version-current">Current</span>
            )}
            <span className="muted small">
              {" "}
              {recipe.reason}. Approved by {recipe.approved_by},{" "}
              {when(recipe.approved_at)}
            </span>
          </summary>
          {recipe.version === 1 ? (
            <pre className="instructions">{recipe.text}</pre>
          ) : (
            <DiffView
              lines={recipe.diff}
              label={`Recipe ${String(recipe.version)}'s changes`}
            />
          )}
        </details>
      ))}
    </div>
  );
}
