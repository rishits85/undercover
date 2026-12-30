import type { DecisionKind, RunStatus, Status, VersionStatus } from "../api";
import {
  decisionLabels,
  runLabels,
  statusLabels,
  versionLabels,
} from "../format";

export function StatusChip({ status }: Readonly<{ status: Status }>) {
  return (
    <span className={`chip status-${status}`}>{statusLabels[status]}</span>
  );
}

export function SentBackChip() {
  return (
    <span
      className="chip sent-back"
      title="A handler sent it back to the agent"
    >
      Sent back
    </span>
  );
}

export function DecisionChip({
  decision,
}: Readonly<{ decision: DecisionKind }>) {
  return (
    <span className={`chip decision-${decision}`}>
      {decisionLabels[decision]}
    </span>
  );
}

export function RunChip({ status }: Readonly<{ status: RunStatus }>) {
  return <span className={`chip run-${status}`}>{runLabels[status]}</span>;
}

export function VersionChip({
  status,
  current,
}: Readonly<{ status: VersionStatus; current: boolean }>) {
  if (current) return <span className="chip version-current">Current</span>;
  return (
    <span className={`chip version-${status}`}>{versionLabels[status]}</span>
  );
}
