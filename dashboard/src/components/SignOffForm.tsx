import { type SyntheticEvent, useState } from "react";
import { api } from "../api";
import { money } from "../format";
import { useSignedIn } from "../signedIn";

// A held payout is signed off by the signed-in handler, if they can sign off
// payouts over the limit. Anyone else is told why they can't.
export function SignOffForm({
  claimId,
  onSignedOff,
}: Readonly<{ claimId: string; onSignedOff: () => void }>) {
  const { handler, approval_limit } = useSignedIn();
  const [error, setError] = useState<string>();
  const [sending, setSending] = useState(false);

  if (!handler.can_approve_over_limit)
    return (
      <p className="notice" role="note">
        {handler.name} can&apos;t sign off payouts over {money(approval_limit)}.
        A senior handler needs to sign this off.
      </p>
    );

  function submit(event: SyntheticEvent<HTMLFormElement>) {
    event.preventDefault();
    setSending(true);
    api.signOff(claimId).then(onSignedOff, (reason: unknown) => {
      setError(reason instanceof Error ? reason.message : "Sign-off failed");
      setSending(false);
    });
  }

  return (
    <form className="handler-form" onSubmit={submit}>
      <button type="submit" disabled={sending}>
        Sign off as {handler.name}
      </button>
      {error && (
        <p className="form-error" role="alert">
          {error}
        </p>
      )}
    </form>
  );
}
