import type { DiffLine } from "../api";

const MARKS: Record<DiffLine["kind"], string> = {
  added: "+",
  removed: "−",
  same: " ",
  gap: "⋯",
};

const SPOKEN: Record<DiffLine["kind"], string> = {
  added: "Added",
  removed: "Removed",
  same: "Unchanged",
  gap: "Lines left out",
};

// One diff view for the claim agent's instructions and the improver's recipe:
// additions in Sea Green, removals in Coral, and the unchanged lines around them.
export function DiffView({
  lines,
  label,
}: Readonly<{ lines: DiffLine[]; label: string }>) {
  const added = lines.filter((line) => line.kind === "added").length;
  const removed = lines.filter((line) => line.kind === "removed").length;
  if (added + removed === 0) return <p className="muted">No change.</p>;
  return (
    <figure className="diff" aria-label={label}>
      <figcaption className="muted small">
        <span className="diff-count added">{added} added</span>
        <span className="diff-count removed">{removed} removed</span>
      </figcaption>
      <ol className="diff-lines">
        {lines.map((line, index) => (
          <li
            // A diff's lines are fixed, so their positions identify them
            key={index}
            className={`diff-line diff-${line.kind}`}
            aria-label={`${SPOKEN[line.kind]}: ${line.text}`}
          >
            <span className="diff-mark" aria-hidden="true">
              {MARKS[line.kind]}
            </span>
            <span className="diff-text">{line.text || " "}</span>
          </li>
        ))}
      </ol>
    </figure>
  );
}
