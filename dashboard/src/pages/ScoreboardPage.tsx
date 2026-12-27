import { useState } from "react";
import { Link } from "react-router";
import { api, type Evaluation, type LabelledSet } from "../api";
import { RunChip } from "../components/Chips";
import { Message } from "../components/Message";
import { PageHeader } from "../components/PageHeader";
import { StartForm } from "../components/StartForm";
import {
  duration,
  grade,
  modelCost,
  money,
  setLabels,
  share,
  time,
} from "../format";
import { REFRESH_MS, useLoad } from "../useLoad";

export function ScoreboardPage() {
  const { data, error, reload } = useLoad(api.listEvaluations, REFRESH_MS);
  const [labelledSet, setLabelledSet] = useState<LabelledSet>("evaluation");
  const [tiny, setTiny] = useState(false);

  return (
    <>
      <PageHeader
        title="Scoreboard"
        description="Each evaluation works copies of a labelled set's claims, through the same dispatcher and claim agent as a dispatch, and scores the agent's decisions against our handlers'. The copies never show in the queue."
      />
      <section className="panel" aria-labelledby="start-title">
        <h2 id="start-title">Start an evaluation</h2>
        <StartForm
          label="Start an evaluation"
          start={(concurrency) =>
            api.startEvaluation(labelledSet, tiny, concurrency)
          }
          onStarted={reload}
        >
          <label>
            Set
            <select
              value={labelledSet}
              onChange={(event) => {
                setLabelledSet(event.target.value as LabelledSet);
              }}
            >
              <option value="evaluation">{setLabels.evaluation}</option>
              <option value="held_out">{setLabels.held_out}</option>
            </select>
          </label>
          <label className="checkbox">
            <input
              type="checkbox"
              checked={tiny}
              onChange={(event) => {
                setTiny(event.target.checked);
              }}
            />
            Just its five tiny claims
          </label>
        </StartForm>
      </section>
      <section className="panel table-scroll" aria-label="Evaluations">
        {data ? (
          <EvaluationTable evaluations={data} />
        ) : (
          <Message error={error} />
        )}
      </section>
    </>
  );
}

function EvaluationTable({
  evaluations,
}: Readonly<{ evaluations: Evaluation[] }>) {
  if (evaluations.length === 0)
    return <p className="muted">No evaluation has run yet. Start one above.</p>;
  return (
    <table className="table">
      <thead>
        <tr>
          <th>Evaluation</th>
          <th>Started</th>
          <th>Set</th>
          <th className="num">Claims</th>
          <th className="num">Agents</th>
          <th className="num">Version</th>
          <th>Model</th>
          <th>State</th>
          <th className="num">Decision accuracy</th>
          <th className="num">Accuracy</th>
          <th className="num">Grade</th>
          <th className="num">Cost of mistakes</th>
          <th className="num">Straight through</th>
          <th className="num">Model cost per claim</th>
          <th className="num">Time per claim</th>
          <th className="num">Run time</th>
          <th className="num">Judge's cost</th>
        </tr>
      </thead>
      <tbody>
        {evaluations.map(({ run, measures, judge_cost }) => (
          <tr key={run.run_id}>
            <td>
              <Link to={`/scoreboard/${String(run.run_id)}`}>
                Evaluation {run.run_id}
              </Link>
            </td>
            <td className="nowrap">{time(run.started_at)}</td>
            <td className="nowrap">
              {setLabels[run.labelled_set ?? "evaluation"]}
              {run.tiny && ", tiny"}
            </td>
            <td className="num mono">{run.claims.length}</td>
            <td className="num mono">{run.concurrency}</td>
            <td className="num mono">{run.version}</td>
            <td className="small">
              {run.model} ({run.reasoning_effort})
            </td>
            <td>
              <RunChip status={run.status} />
            </td>
            <td className="num mono">{share(measures.decision_accuracy)}</td>
            <td className="num mono">{share(measures.accuracy)}</td>
            <td className="num mono">{grade(measures.grade)}</td>
            <td className="num mono">{money(measures.cost_of_mistakes)}</td>
            <td className="num mono">{share(measures.straight_through)}</td>
            <td className="num mono">{modelCost(measures.cost_per_claim)}</td>
            <td className="num mono">{duration(measures.seconds_per_claim)}</td>
            <td className="num mono">{duration(measures.run_seconds)}</td>
            <td className="num mono">{modelCost(judge_cost)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
