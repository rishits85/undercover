import { useState } from "react";
import { type Proposal, api } from "../api";
import { money } from "../format";
import { useSignedIn } from "../signedIn";
import { ConfirmDialog } from "./ConfirmDialog";
import { DiffView } from "./DiffView";

type Choice = "approve" | "reject";

const WHAT_HAPPENS = {
  change: {
    approve:
      "The improver saves it as a new version and evaluates it. Code keeps it only if it does better on the held-out set.",
    reject: "The improver reads your reason and may propose again.",
  },
  recipe: {
    approve: "The improver follows the new recipe from the next round.",
    reject: "The improver reads your reason and may propose again.",
  },
};
const VERBS = { approve: "Approve", reject: "Reject" };

// What the improver is waiting for a handler to decide: a change to the claim
// agent, with the model and reasoning effort before and after and the
// instructions as a diff, or a new recipe as a diff. A rejection needs a reason,
// which goes back to the improver.
export function ProposalPanel({
  proposal,
  onDecided,
}: Readonly<{ proposal: Proposal; onDecided: () => void }>) {
  const { handler, approval_limit } = useSignedIn();
  const [reason, setReason] = useState("");
  const [confirming, setConfirming] = useState<Choice>();
  const [error, setError] = useState<string>();
  const [sending, setSending] = useState(false);
  const isChange = proposal.kind === "change";
  const title = isChange
    ? "A change to the claim agent is waiting for approval"
    : "A new recipe is waiting for approval";

  function decide(choice: Choice) {
    setConfirming(undefined);
    setSending(true);
    setError(undefined);
    api
      .decideProposal(
        proposal.proposal_id,
        choice,
        choice === "reject" ? reason.trim() : "",
      )
      .then(onDecided, (failure: unknown) => {
        setError(
          failure instanceof Error ? failure.message : "The decision failed",
        );
        setSending(false);
      });
  }

  return (
    <section className="panel proposal" aria-labelledby="proposal-title">
      <h2 id="proposal-title">{title}</h2>
      <p>
        <span className="muted">The improver&apos;s reason: </span>
        {proposal.reason}
      </p>
      {isChange && (
        <table className="table compact before-after">
          <thead>
            <tr>
              <th />
              <th>Before</th>
              <th>Proposed</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <th scope="row">Model</th>
              <td className="mono">{proposal.model_before}</td>
              <td className="mono">{proposal.model}</td>
            </tr>
            <tr>
              <th scope="row">Reasoning effort</th>
              <td>{proposal.effort_before}</td>
              <td>{proposal.reasoning_effort}</td>
            </tr>
          </tbody>
        </table>
      )}
      <h3 className="diff-title">
        {isChange ? "Changes to the instructions" : "Changes to the recipe"}
      </h3>
      <DiffView
        lines={proposal.diff}
        label={
          isChange ? "Changes to the instructions" : "Changes to the recipe"
        }
      />
      {handler.can_approve_over_limit ? (
        <div className="decision-form">
          <label className="feedback-text">
            Reason for rejecting, which the improver reads
            <textarea
              rows={2}
              value={reason}
              onChange={(event) => {
                setReason(event.target.value);
              }}
            />
          </label>
          <div className="form-actions">
            <button
              type="button"
              className="danger"
              disabled={sending || !reason.trim()}
              onClick={() => {
                setConfirming("reject");
              }}
            >
              Reject
            </button>
            <button
              type="button"
              disabled={sending}
              onClick={() => {
                setConfirming("approve");
              }}
            >
              Approve
            </button>
          </div>
        </div>
      ) : (
        <p className="notice" role="note">
          {handler.name} can&apos;t sign off payouts over{" "}
          {money(approval_limit)}, so can&apos;t approve or reject the
          improver&apos;s proposals. A senior handler can.
        </p>
      )}
      {error && (
        <p className="form-error" role="alert">
          {error}
        </p>
      )}
      {confirming && (
        <ConfirmDialog
          title={`${VERBS[confirming]} this ${proposal.kind}?`}
          confirmLabel={VERBS[confirming]}
          onConfirm={() => {
            decide(confirming);
          }}
          onCancel={() => {
            setConfirming(undefined);
          }}
        >
          <p>{WHAT_HAPPENS[proposal.kind][confirming]}</p>
        </ConfirmDialog>
      )}
    </section>
  );
}
