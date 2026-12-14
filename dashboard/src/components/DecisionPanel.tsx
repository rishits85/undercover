import type { Claim, Decision } from "../api";
import { money, time } from "../format";
import { DecisionChip } from "./Chips";
import { SignOffForm } from "./SignOffForm";

export function DecisionPanel({
  claim,
  onSignedOff,
}: Readonly<{ claim: Claim; onSignedOff: () => void }>) {
  const { decision } = claim;

  return (
    <section className="panel" aria-labelledby="decision-title">
      <h2 id="decision-title">Decision</h2>
      {decision && <DecisionDetails decision={decision} />}
      {!decision && claim.failure !== null && (
        <p className="failure">
          The agent's last run failed: {claim.failure}.{" "}
          {claim.status === "needs_handler"
            ? "It failed twice, so the agent leaves it for a handler."
            : "The next run of the agent picks it up again."}
        </p>
      )}
      {!decision && claim.failure === null && (
        <p className="muted">{undecided(claim)}</p>
      )}
      <Payments claim={claim} />
      {decision && claim.status === "waiting_for_sign_off" && (
        <div className="sign-off">
          <p>
            The payout of <span className="mono">{money(decision.payout)}</span>{" "}
            is over the approval limit and waits for a handler's sign-off.
          </p>
          <SignOffForm claimId={claim.claim_id} onSignedOff={onSignedOff} />
        </div>
      )}
    </section>
  );
}

function undecided(claim: Claim): string {
  if (claim.status === "in_progress")
    return "The agent is working on this claim.";
  if (claim.feedback.length > 0)
    return "Sent back to the agent. It works the claim again on its next run.";
  return "The agent hasn't started on this claim.";
}

function DecisionDetails({ decision }: Readonly<{ decision: Decision }>) {
  return (
    <>
      <div className="decision-line">
        <DecisionChip decision={decision.decision} />
        {decision.decision === "approve" && (
          <span className="payout mono">{money(decision.payout)}</span>
        )}
      </div>
      <p className="section-ref">{decision.section}</p>
      <p className="reason">{decision.reason}</p>
      <p className="small muted">Decided at {time(decision.decided_at)}</p>
    </>
  );
}

function Payments({ claim }: Readonly<{ claim: Claim }>) {
  const { decision, payment } = claim;
  const paidEarlier = claim.amount_paid - (payment?.amount ?? 0);
  const unpaid =
    decision?.decision === "approve" &&
    !payment &&
    claim.status === "decided" &&
    claim.amount_paid < decision.payout;

  return (
    <>
      {payment && (
        <p className="payment">
          Paid <span className="mono">{money(payment.amount)}</span>
          {payment.signed_off_by && `, signed off by ${payment.signed_off_by}`}
        </p>
      )}
      {paidEarlier > 0 && (
        <p className="payment">
          Paid <span className="mono">{money(paidEarlier)}</span> under an
          earlier decision
        </p>
      )}
      {unpaid && <p className="payment">Not paid yet</p>}
    </>
  );
}
