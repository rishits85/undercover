import { type SyntheticEvent, useState } from "react";
import { api } from "../api";
import { useLoad } from "../useLoad";

export function FeedbackForm({
  claimId,
  onSent,
}: Readonly<{ claimId: string; onSent: () => void }>) {
  const { data: handlers } = useLoad(api.listHandlers);
  const [handlerId, setHandlerId] = useState("");
  const [feedback, setFeedback] = useState("");
  const [error, setError] = useState<string>();
  const [sending, setSending] = useState(false);

  function submit(event: SyntheticEvent<HTMLFormElement>) {
    event.preventDefault();
    setSending(true);
    api
      .rerun(claimId, handlerId, feedback.trim())
      .then(onSent, (reason: unknown) => {
        setError(reason instanceof Error ? reason.message : "Sending failed");
        setSending(false);
      });
  }

  return (
    <section className="panel" aria-labelledby="feedback-title">
      <h2 id="feedback-title">Send back to the agent</h2>
      <p className="muted">
        Tell the agent what it should know, and it works the claim again on its
        next run.
      </p>
      <form className="handler-form feedback-form" onSubmit={submit}>
        <label>
          Handler
          <select
            value={handlerId}
            onChange={(event) => {
              setHandlerId(event.target.value);
            }}
          >
            <option value="" disabled>
              Choose a handler
            </option>
            {handlers?.map((handler) => (
              <option key={handler.handler_id} value={handler.handler_id}>
                {handler.name}
              </option>
            ))}
          </select>
        </label>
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
        <button
          type="submit"
          disabled={!handlerId || !feedback.trim() || sending}
        >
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
