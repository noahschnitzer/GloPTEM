import { formatLength } from "./format";
import type { Acquisition, Placement } from "./records";

interface Props {
  acquisitions: Acquisition[];
  placements: Map<string, Placement>;
  colourOf: (a: Acquisition) => [number, number, number];
  selected?: string;
  onSelect: (id: string) => void;
}

const [W, H, PAD] = [300, 120, 8];

/** How far matching moved each image from where the stage put it, over time. A jump shows a slip. */
export function Corrections({ acquisitions, placements, colourOf, selected, onSelect }: Props) {
  const points = acquisitions.flatMap((a) => {
    const p = placements.get(a.id);
    if (!p || (p.support !== "matched" && p.support !== "manual") || !p.position || !p.stage_position) return [];
    const moved = Math.hypot(p.position[0] - p.stage_position[0], p.position[1] - p.stage_position[1]);
    return [{ a, moved, time: Date.parse(a.time_start) }];
  });
  if (!points.length) {
    return (
      <section aria-label="Corrections">
        <h2>Correction by matching</h2>
        <small className="hint">Appears once an image is matched: how far matching moved it from where the stage put it.</small>
      </section>
    );
  }
  const times = points.map((p) => p.time);
  const [t0, t1] = [Math.min(...times), Math.max(...times)];
  const top = Math.max(...points.map((p) => p.moved)) * 1.1 || 1;
  const x = (t: number) => PAD + (t1 > t0 ? ((t - t0) / (t1 - t0)) * (W - 2 * PAD) : (W - 2 * PAD) / 2);
  const y = (m: number) => H - PAD - (m / top) * (H - 2 * PAD);
  const sorted = points.map((p) => p.moved).toSorted((a, b) => a - b);
  const median = sorted[Math.floor(sorted.length / 2)]!;
  const largest = points.reduce((b, p) => (p.moved > b.moved ? p : b));
  return (
    <section aria-label="Corrections">
      <div className="section-head">
        <h2>Correction by matching</h2>
        <small>{points.length} matched</small>
      </div>
      <svg className="corrections" viewBox={`0 0 ${W} ${H}`} role="img" aria-label="Correction of each matched image over time">
        <line className="axis" x1={PAD} x2={W - PAD} y1={H - PAD} y2={H - PAD} />
        <line className="median" x1={PAD} x2={W - PAD} y1={y(median)} y2={y(median)} />
        <text className="tick" x={PAD} y={PAD + 4}>{formatLength(top)}</text>
        {points.map((p) => (
          <circle
            key={p.a.id}
            cx={x(p.time)}
            cy={y(p.moved)}
            r={p.a.id === selected ? 5 : 3.5}
            fill={`rgb(${colourOf(p.a)})`}
            stroke={p.a.id === selected ? "#fff" : "none"}
            strokeWidth={1.5}
            onClick={() => onSelect(p.a.id)}
          >
            <title>{`${p.a.name}: moved ${formatLength(p.moved)}`}</title>
          </circle>
        ))}
      </svg>
      <small className="hint">
        Median {formatLength(median)}, largest {formatLength(largest.moved)} ({largest.a.name}). The line is the median;
        time runs left to right.
      </small>
    </section>
  );
}
