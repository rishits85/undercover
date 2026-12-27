import type { Round } from "../api";
import { grade, share } from "../format";

const WIDTH = 640;
const HEIGHT = 220;
const PAD = { top: 16, right: 48, bottom: 36, left: 48 };

interface Point {
  label: string;
  accuracy: number;
  grade: number | null;
  kept: boolean;
}

// The held-out accuracy and grade of each version tried, from the rounds: the
// version a first round started from, then each version a round tried.
function points(rounds: Round[]): Point[] {
  const oldest = [...rounds].sort((a, b) => a.round_id - b.round_id);
  const found: Point[] = [];
  const first = oldest.find((round) => round.held_out_before);
  if (first?.held_out_before)
    found.push({
      label: `v${String(first.base_version)}`,
      accuracy: first.held_out_before.accuracy,
      grade: first.held_out_before.grade,
      kept: true,
    });
  for (const round of oldest)
    if (round.version_tried !== null && round.held_out_after)
      found.push({
        label: `v${String(round.version_tried)}`,
        accuracy: round.held_out_after.accuracy,
        grade: round.held_out_after.grade,
        kept: round.verdict === "kept",
      });
  return found;
}

export function VersionChart({ rounds }: Readonly<{ rounds: Round[] }>) {
  const data = points(rounds);
  if (data.length === 0)
    return (
      <p className="muted">
        The chart fills in once a round has tried a version.
      </p>
    );
  const inner = {
    w: WIDTH - PAD.left - PAD.right,
    h: HEIGHT - PAD.top - PAD.bottom,
  };
  const x = (i: number) =>
    PAD.left +
    (data.length === 1 ? inner.w / 2 : (i * inner.w) / (data.length - 1));
  const yAccuracy = (value: number) => PAD.top + inner.h * (1 - value);
  const yGrade = (value: number) => PAD.top + inner.h * (1 - value / 3);
  const line = (y: (p: Point) => number | null) =>
    data
      .map((p, i) => [x(i), y(p)] as const)
      .filter((pair): pair is readonly [number, number] => pair[1] !== null)
      .map(([px, py]) => `${String(px)},${String(py)}`)
      .join(" ");
  const summary = data
    .map(
      (p) =>
        `${p.label}: accuracy ${share(p.accuracy)}, grade ${grade(p.grade)}${p.kept ? "" : ", rolled back"}`,
    )
    .join("; ");

  return (
    <figure className="chart">
      <svg
        viewBox={`0 0 ${String(WIDTH)} ${String(HEIGHT)}`}
        role="img"
        aria-label={`Held-out accuracy and grade by version. ${summary}`}
      >
        {[0, 0.5, 1].map((tick) => (
          <g key={tick}>
            <line
              className="chart-grid"
              x1={PAD.left}
              x2={WIDTH - PAD.right}
              y1={yAccuracy(tick)}
              y2={yAccuracy(tick)}
            />
            <text
              className="chart-axis"
              x={PAD.left - 8}
              y={yAccuracy(tick) + 4}
              textAnchor="end"
            >
              {share(tick)}
            </text>
            <text
              className="chart-axis"
              x={WIDTH - PAD.right + 8}
              y={yAccuracy(tick) + 4}
            >
              {(tick * 3).toFixed(1)}
            </text>
          </g>
        ))}
        <polyline
          className="chart-line accuracy"
          points={line((p) => yAccuracy(p.accuracy))}
        />
        <polyline
          className="chart-line grade"
          points={line((p) => (p.grade === null ? null : yGrade(p.grade)))}
        />
        {data.map((p, i) => (
          <g key={p.label}>
            <circle
              className={`chart-point accuracy${p.kept ? "" : " rolled-back"}`}
              cx={x(i)}
              cy={yAccuracy(p.accuracy)}
              r={5}
            />
            {p.grade !== null && (
              <circle
                className={`chart-point grade${p.kept ? "" : " rolled-back"}`}
                cx={x(i)}
                cy={yGrade(p.grade)}
                r={5}
              />
            )}
            <text
              className="chart-axis"
              x={x(i)}
              y={HEIGHT - 12}
              textAnchor="middle"
            >
              {p.label}
            </text>
          </g>
        ))}
      </svg>
      <figcaption className="chart-legend small">
        <span className="legend accuracy">Accuracy, left axis</span>
        <span className="legend grade">Grade from 0 to 3, right axis</span>
        <span className="legend rolled-back">Hollow: rolled back</span>
      </figcaption>
    </figure>
  );
}
