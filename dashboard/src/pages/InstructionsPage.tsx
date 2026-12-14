import { api } from "../api";
import { Message } from "../components/Message";
import { useLoad } from "../useLoad";

export function InstructionsPage() {
  const { data, error } = useLoad(api.getInstructions);

  return (
    <>
      <h1>Agent instructions</h1>
      <p className="lead">
        What the agent reads before it runs the queue and before it works a
        claim. The policy wording and the claims manual are not here: the agent
        looks them up a section at a time. This page is read only.
      </p>
      {data ? (
        <>
          <h2>Running the queue</h2>
          <section className="panel">
            <pre className="instructions">{data.queue}</pre>
          </section>
          <h2>Working a claim</h2>
          <section className="panel">
            <pre className="instructions">{data.claim}</pre>
          </section>
        </>
      ) : (
        <section className="panel">
          <Message error={error} />
        </section>
      )}
    </>
  );
}
