import { Link } from "react-router";
import { api, type Run } from "../api";
import { duration, modelCost, money } from "../format";
import { REFRESH_MS, useLoad } from "../useLoad";
import { DecisionChip, RunChip, StatusChip } from "./Chips";
import { StartForm } from "./StartForm";

export function DispatchPanel() {
  const { data: run, reload } = useLoad(api.getLatestDispatch, REFRESH_MS);

  return (
    <section className="panel run" aria-labelledby="run-title">
      <h2 id="run-title">Dispatch</h2>
      <StartForm
        label="Start a dispatch"
        start={api.startDispatch}
        onStarted={reload}
      />
      {run ? (
        <DispatchDetails run={run} />
      ) : (
        <p className="muted">
          No dispatch has run yet. Choose how many claim agents work at once and
          start one.
        </p>
      )}
    </section>
  );
}

function DispatchDetails({ run }: Readonly<{ run: Run }>) {
  return (
    <>
      <div className="run-heading">
        <span className="mono">Dispatch {run.run_id}</span>
        <RunChip status={run.status} />
        <span className="muted small">
          Version {run.version}, {run.concurrency} claim agents at once,{" "}
          {run.model} ({run.reasoning_effort} reasoning)
        </span>
      </div>
      <div className="run-totals">
        <span>
          Model cost <span className="mono">{modelCost(run.cost)}</span>
        </span>
        <span>
          Time <span className="mono">{duration(run.seconds)}</span>
        </span>
        <span>
          Claims <span className="mono">{run.claims.length}</span>
        </span>
      </div>
      {run.claims.length > 0 && (
        <div className="table-scroll">
          <table className="table">
            <thead>
              <tr>
                <th>Claim</th>
                <th>Summary</th>
                <th>State</th>
                <th>Agent</th>
                <th>Decision</th>
                <th className="num">Payout</th>
                <th className="num">Time</th>
                <th className="num">Model cost</th>
              </tr>
            </thead>
            <tbody>
              {run.claims.map((claim) => (
                <tr key={claim.claim_id}>
                  <td className="nowrap">
                    <Link className="mono" to={`/claims/${claim.claim_id}`}>
                      {claim.claim_id}
                    </Link>
                  </td>
                  <td>{claim.summary}</td>
                  <td>
                    <StatusChip status={claim.status} />
                  </td>
                  <td className="mono">{claim.agent ?? ""}</td>
                  <td>
                    {claim.decision && (
                      <DecisionChip decision={claim.decision} />
                    )}
                  </td>
                  <td className="num mono">
                    {claim.payout !== null && money(claim.payout)}
                  </td>
                  <td className="num mono">{duration(claim.seconds)}</td>
                  <td className="num mono">{modelCost(claim.cost)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {run.summary && <p className="run-summary">{run.summary}</p>}
    </>
  );
}
