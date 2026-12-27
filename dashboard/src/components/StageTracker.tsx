import type { Round, RoundStage } from "../api";
import { stageLabels } from "../format";

const STAGES: RoundStage[] = [
  "first_evaluations",
  "improving",
  "waiting_for_change",
  "evaluating",
  "verdict",
  "waiting_for_recipe",
  "finished",
];
const COUNTED: RoundStage[] = ["first_evaluations", "evaluating"];

// Where a round has got to, as it happens: each stage in order, the current one
// marked, with its evaluations 1, 2 or 3 of 3.
export function StageTracker({ round }: Readonly<{ round: Round }>) {
  const current = STAGES.indexOf(round.stage);
  if (round.stage === "stopped")
    return (
      <p className="stage-stopped" role="status">
        Stopped by {round.stopped_by}
        {round.verdict === null
          ? ". The current version is as it was."
          : ", after its verdict."}
      </p>
    );
  return (
    <ol className="stages" aria-label="Where the round has got to">
      {STAGES.map((stage, index) => {
        let state = "to-come";
        if (index < current) state = "done";
        if (index === current) state = "current";
        const counted =
          index === current && COUNTED.includes(stage) && round.progress > 0;
        return (
          <li
            key={stage}
            className={`stage stage-${state}`}
            aria-current={index === current ? "step" : undefined}
          >
            <span className="stage-dot" aria-hidden="true" />
            <span>
              {stageLabels[stage]}
              {counted && <span className="mono"> {round.progress} of 3</span>}
            </span>
          </li>
        );
      })}
    </ol>
  );
}
