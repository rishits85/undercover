import { useCallback } from "react";
import { Link, useParams } from "react-router";
import { ApiError, api } from "../api";
import { DecisionChip, RunChip, StatusChip } from "../components/Chips";
import { Message } from "../components/Message";
import { PageHeader } from "../components/PageHeader";
import {
  check,
  duration,
  grade,
  modelCost,
  money,
  setLabels,
  share,
} from "../format";
import { REFRESH_MS, useLoad } from "../useLoad";

export function EvaluationPage() {
  const { runId = "" } = useParams();
  const load = useCallback(() => api.getEvaluation(runId), [runId]);
  const { data: evaluation, error } = useLoad(load, REFRESH_MS);

  if (!evaluation) {
    if (error instanceof ApiError && error.status === 404)
      return <p className="message">Evaluation not found</p>;
    return <Message error={error} />;
  }
  const { run, measures, judge_cost, claims } = evaluation;
  const misses = claims.filter((claim) => !claim.right).length;

  return (
    <>
      <PageHeader
        title={`Evaluation ${String(run.run_id)}`}
        back={{ to: "/scoreboard", label: "Scoreboard" }}
        description={
          <>
            {setLabels[run.labelled_set ?? "evaluation"]}
            {run.tiny && ", its five tiny claims"}, version {run.version},{" "}
            {run.concurrency} claim agents at once, {run.model} (
            {run.reasoning_effort} reasoning).{" "}
            {misses === 0
              ? "No misses."
              : `${String(misses)} of ${String(claims.length)} claims missed.`}
          </>
        }
      >
        <RunChip status={run.status} />
      </PageHeader>
      <section className="tiles" aria-label="Measures">
        <Measure
          name="Decision accuracy"
          value={share(measures.decision_accuracy)}
        />
        <Measure name="Accuracy" value={share(measures.accuracy)} />
        <Measure name="Grade" value={grade(measures.grade)} />
        <Measure
          name="Cost of mistakes"
          value={money(measures.cost_of_mistakes)}
        />
        <Measure
          name="Straight through"
          value={share(measures.straight_through)}
        />
        <Measure
          name="Model cost per claim"
          value={modelCost(measures.cost_per_claim)}
        />
        <Measure
          name="Time per claim"
          value={duration(measures.seconds_per_claim)}
        />
        <Measure name="Run time" value={duration(measures.run_seconds)} />
        <Measure name="Judge's cost" value={modelCost(judge_cost)} />
      </section>
      <section className="panel table-scroll" aria-label="Claims">
        <table className="table">
          <thead>
            <tr>
              <th>Copy</th>
              <th>Of</th>
              <th>Summary</th>
              <th>State</th>
              <th>Handler</th>
              <th className="num">Handler's payout</th>
              <th>Agent</th>
              <th className="num">Agent's payout</th>
              <th className="num">Mistake cost</th>
              <th className="num">Grade</th>
              <th>Same grounds</th>
              <th>Same section</th>
              <th className="num">Time</th>
              <th className="num">Model cost</th>
              <th>Agent's reason</th>
            </tr>
          </thead>
          <tbody>
            {claims.map((claim) => (
              <tr key={claim.claim_id} className={claim.right ? "" : "miss"}>
                <td className="nowrap">
                  <Link className="mono" to={`/claims/${claim.claim_id}`}>
                    {claim.claim_id}
                  </Link>
                  {!claim.right && <span className="chip miss-chip">Miss</span>}
                </td>
                <td className="mono">{claim.copy_of}</td>
                <td>{claim.summary}</td>
                <td>
                  <StatusChip status={claim.status} />
                </td>
                <td>
                  <DecisionChip decision={claim.handler_decision} />
                </td>
                <td className="num mono">{money(claim.handler_payout)}</td>
                <td>
                  <DecisionChip decision={claim.agent_decision} />
                </td>
                <td className="num mono">{money(claim.agent_payout)}</td>
                <td className="num mono">{money(claim.mistake_cost)}</td>
                <td className="num mono nowrap">
                  {claim.letter ? (
                    <>
                      <span className="grade-letter">{claim.letter}</span>{" "}
                      {grade(claim.grade)}
                    </>
                  ) : (
                    <span className="muted">Not graded</span>
                  )}
                </td>
                <td>{check(claim.same_grounds)}</td>
                <td>{check(claim.same_section)}</td>
                <td className="num mono">{duration(claim.seconds)}</td>
                <td className="num mono">{modelCost(claim.cost)}</td>
                <td className="small">{claim.reason}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
    </>
  );
}

function Measure({ name, value }: Readonly<{ name: string; value: string }>) {
  return (
    <div className="panel tile" aria-label={`${name}: ${value}`}>
      <span className="tile-count mono">{value}</span>
      <span className="tile-label">{name}</span>
    </div>
  );
}
