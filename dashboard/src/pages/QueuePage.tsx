import { Link } from "react-router";
import { api, type Status } from "../api";
import { DecisionChip, SentBackChip, StatusChip } from "../components/Chips";
import { DispatchPanel } from "../components/DispatchPanel";
import { Message } from "../components/Message";
import { PageHeader } from "../components/PageHeader";
import { date, label, money, statusLabels } from "../format";
import { REFRESH_MS, useLoad } from "../useLoad";

const states: Status[] = [
  "waiting",
  "in_progress",
  "waiting_for_sign_off",
  "decided",
  "failed",
  "needs_handler",
];

export function QueuePage() {
  const { data: claims, error } = useLoad(api.listClaims, REFRESH_MS);
  if (!claims) return <Message error={error} />;

  return (
    <>
      <PageHeader
        title="Claims queue"
        description="Every claim waiting for the agent, being worked or decided. Start a dispatch to work the queue, and sign off payouts the system holds."
      />
      <section className="tiles" aria-label="Claims by state">
        {states.map((status) => {
          const count = claims.filter((c) => c.status === status).length;
          return (
            <div
              className="panel tile"
              key={status}
              aria-label={`${statusLabels[status]}: ${String(count)}`}
            >
              <StatusChip status={status} />
              <span className="tile-count mono">{count}</span>
            </div>
          );
        })}
      </section>
      <DispatchPanel />
      <section className="panel table-scroll" aria-label="Queue">
        <table className="table">
          <thead>
            <tr>
              <th>Claim</th>
              <th>Customer</th>
              <th>Type</th>
              <th>Summary</th>
              <th className="num">Claimed</th>
              <th>Submitted</th>
              <th>State</th>
              <th>Agent</th>
              <th>Decision</th>
              <th className="num">Payout</th>
            </tr>
          </thead>
          <tbody>
            {claims.map((claim) => (
              <tr key={claim.claim_id}>
                <td className="nowrap">
                  <Link className="mono" to={`/claims/${claim.claim_id}`}>
                    {claim.claim_id}
                  </Link>
                </td>
                <td>{claim.customer_name}</td>
                <td>{label(claim.claim_type)}</td>
                <td>{claim.summary}</td>
                <td className="num mono">{money(claim.amount_claimed)}</td>
                <td className="nowrap">{date(claim.submitted_on)}</td>
                <td>
                  <span className="chips">
                    <StatusChip status={claim.status} />
                    {claim.sent_back && <SentBackChip />}
                  </span>
                </td>
                <td className="nowrap small">{claim.worked_by}</td>
                <td>
                  {claim.decision && <DecisionChip decision={claim.decision} />}
                </td>
                <td className="num mono">
                  {claim.payout !== null && money(claim.payout)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
    </>
  );
}
