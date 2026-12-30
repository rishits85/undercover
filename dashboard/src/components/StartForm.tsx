import { type ReactNode, type SyntheticEvent, useState } from "react";

export function StartForm({
  label,
  start,
  onStarted,
  children,
}: Readonly<{
  label: string;
  start: (concurrency: number) => Promise<unknown>;
  onStarted: () => void;
  children?: ReactNode;
}>) {
  const [concurrency, setConcurrency] = useState(3);
  const [message, setMessage] = useState<string>();
  const [error, setError] = useState<string>();
  const [sending, setSending] = useState(false);

  function submit(event: SyntheticEvent<HTMLFormElement>) {
    event.preventDefault();
    setSending(true);
    setError(undefined);
    setMessage(undefined);
    start(concurrency).then(
      () => {
        setMessage(
          `Starting with ${String(concurrency)} claim agents at once.`,
        );
        setSending(false);
        onStarted();
      },
      (reason: unknown) => {
        setError(reason instanceof Error ? reason.message : "It didn't start");
        setSending(false);
      },
    );
  }

  return (
    <form className="handler-form" onSubmit={submit}>
      {children}
      <label>
        Claim agents at once
        <input
          type="number"
          min={1}
          max={25}
          value={concurrency}
          onChange={(event) => {
            setConcurrency(Number(event.target.value));
          }}
        />
      </label>
      <button
        type="submit"
        disabled={sending || concurrency < 1 || concurrency > 25}
      >
        {label}
      </button>
      {message && <p className="small muted">{message}</p>}
      {error && (
        <p className="form-error" role="alert">
          {error}
        </p>
      )}
    </form>
  );
}
