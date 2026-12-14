import { api } from "../api";
import { TodoChip } from "./Chips";
import { REFRESH_MS, useLoad } from "../useLoad";

export function CurrentRun() {
  const { data: run } = useLoad(api.getLatestRun, REFRESH_MS);
  if (!run) return null;

  return (
    <section className="panel run" aria-labelledby="run-title">
      <h2 id="run-title">Current run</h2>
      <p className="muted small">
        {run.cap === 0
          ? "No cap on claims"
          : `Capped at ${String(run.cap)} claims`}
        {run.status === "stopped" && ", stopped early"}
        {run.status === "running" && ", still working"}
      </p>
      <ul className="todo-list">
        {run.todos.map((todo) => (
          <li key={todo.text}>
            <TodoChip status={todo.status} />
            <span>{todo.text}</span>
          </li>
        ))}
      </ul>
      {run.summary && <p className="run-summary">{run.summary}</p>}
    </section>
  );
}
