import type { Claim } from "../api";
import { money, time } from "../format";
import { DecisionChip } from "./Chips";

export function RerunHistory({ claim }: Readonly<{ claim: Claim }>) {
  const events = [
    ...claim.earlier_decisions.map((decision) => ({
      at: decision.decided_at,
      body: (
        <>
          <div className="decision-line">
            <DecisionChip decision={decision.decision} />
            {decision.decision === "approve" && (
              <span className="mono">{money(decision.payout)}</span>
            )}
          </div>
          <p className="section-ref">{decision.section}</p>
          <p className="reason">{decision.reason}</p>
          {decision.payment && (
            <p className="small">
              Paid{" "}
              <span className="mono">{money(decision.payment.amount)}</span>
            </p>
          )}
          <p className="small muted">Decided at {time(decision.decided_at)}</p>
        </>
      ),
    })),
    ...claim.feedback.map((feedback) => ({
      at: feedback.created_at,
      body: (
        <>
          <p className="step-label">Feedback from {feedback.handler_name}</p>
          <p className="reason">{feedback.text}</p>
          <p className="small muted">Sent at {time(feedback.created_at)}</p>
        </>
      ),
    })),
  ].sort((a, b) => a.at.localeCompare(b.at));

  if (events.length === 0) return null;
  return (
    <section className="panel" aria-labelledby="rerun-history-title">
      <h2 id="rerun-history-title">Earlier decisions and feedback</h2>
      <ol className="history">
        {events.map((event, index) => (
          <li key={index}>{event.body}</li>
        ))}
      </ol>
    </section>
  );
}
