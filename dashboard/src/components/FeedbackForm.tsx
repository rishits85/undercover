import { type SyntheticEvent, useState } from "react";
import { api } from "../api";
import { useSignedIn } from "../signedIn";

export function FeedbackForm({
  claimId,
  onSent,
}: Readonly<{ claimId: string; onSent: () => void }>) {
  const { handler } = useSignedIn();
  const [feedback, setFeedback] = useState("");
  const [error, setError] = useState<string>();
  const [sending, setSending] = useState(false);

  function submit(event: SyntheticEvent<HTMLFormElement>) {
    event.preventDefault();
    setSending(true);
    api.rerun(claimId, feedback.trim()).then(onSent, (reason: unknown) => {
      setError(reason instanceof Error ? reason.message : "Sending failed");
      setSending(false);
    });
  }

  return (
    <section className="panel" aria-labelledby="feedback-title">
      <h2 id="feedback-title">Send back to the agent</h2>
      <p className="muted">
        Tell the agent what it should know, and it works the claim again on its
        next run. It is sent as {handler.name}.
      </p>
      <form className="handler-form feedback-form" onSubmit={submit}>
        <label className="feedback-text">
          Feedback
          <textarea
            rows={4}
            value={feedback}
            onChange={(event) => {
              setFeedback(event.target.value);
            }}
          />
        </label>
        <button type="submit" disabled={!feedback.trim() || sending}>
          Send back to the agent
        </button>
        {error && (
          <p className="form-error" role="alert">
            {error}
          </p>
        )}
      </form>
    </section>
  );
}
