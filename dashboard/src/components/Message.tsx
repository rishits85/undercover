// A loading, empty or error state that says what to do next.
export function Message({
  error,
  empty,
}: Readonly<{ error?: Error; empty?: string }>) {
  if (error)
    return (
      <div className="message" role="alert">
        <p>{error.message}</p>
        <p className="muted small">
          Check that the platform is running with npm run dev, then reload the
          page.
        </p>
      </div>
    );
  return (
    <p className="message muted" role="status">
      {empty ?? "Loading..."}
    </p>
  );
}
