import { useEffect, useRef } from "react";
import { type Pack, type Packable, type Point, ring } from "./packing";
import { useApi } from "./api";
import { previewUrl, signalLabel } from "./previews";
import type { Acquisition, Match, Placement } from "./records";
import { Thumbnail } from "./Thumbnail";

export interface Member extends Packable {
  acquisition: Acquisition;
  placement: Placement;
}

const NODE = 56; // px, the side of a thumbnail in an opened pack

interface Props {
  packs: Pack<Member>[];
  /** Map units to screen pixels */
  project: (p: Point) => Point;
  open?: string;
  /** 0 closed, 1 fully open, eased between */
  spread: number;
  onOpen: (key?: string) => void;
  selected?: string;
  onSelect: (id: string) => void;
  matches: Match[];
  signals: Map<string, string>;
  colourOf: (a: Acquisition) => [number, number, number];
  flagged: Set<string>;
}

/** Circles for packed images, and the ring of thumbnails a circle bursts into when clicked. */
export function Packs({ packs, project, open, spread, onOpen, selected, onSelect, matches, signals, colourOf, flagged }: Props) {
  const base = useApi();
  // Keep drawing the last opened pack while it folds back.
  const last = useRef<string>(undefined);
  if (open) last.current = open;
  const burst = spread > 0 ? packs.find((p) => p.key === last.current) : undefined;

  useEffect(() => {
    if (!open) return;
    const close = (e: KeyboardEvent) => e.key === "Escape" && onOpen(undefined);
    window.addEventListener("keydown", close);
    return () => window.removeEventListener("keydown", close);
  }, [open, onOpen]);

  const rgb = (members: Member[]) => {
    const colours = new Set(members.map((m) => String(colourOf(m.acquisition))));
    return colours.size === 1 ? `rgb(${[...colours][0]})` : "var(--text)";
  };

  let nodes: { member: Member; at: Point; to: Point }[] = [];
  if (burst) {
    const [cx, cy] = project(burst.centre);
    nodes = ring(burst.members.length, NODE).map(([dx, dy], k) => ({
      member: burst.members[k]!,
      at: [cx + dx * spread, cy + dy * spread],
      to: project(burst.members[k]!.centre),
    }));
  }
  const nodeAt = new Map(nodes.map((n) => [n.member.id, n.at]));
  const edges = matches.filter((m) => nodeAt.has(m.parent_id) && nodeAt.has(m.child_id));

  return (
    <div className="packs">
      {burst && (
        <svg className="burst-lines" aria-hidden="true" style={{ opacity: spread }}>
          {nodes.map((n) => (
            <line key={`to-${n.member.id}`} className="tether" x1={n.at[0]} y1={n.at[1]} x2={n.to[0]} y2={n.to[1]} />
          ))}
          {nodes.map((n) => <circle key={`real-${n.member.id}`} className="tether-end" cx={n.to[0]} cy={n.to[1]} r={3} />)}
          {edges.map((m) => {
            const [a, b] = [nodeAt.get(m.parent_id)!, nodeAt.get(m.child_id)!];
            return <line key={m.id} className="edge" x1={a[0]} y1={a[1]} x2={b[0]} y2={b[1]} />;
          })}
        </svg>
      )}
      {packs.map((p) => {
        const [x, y] = project(p.centre);
        const names = p.members.map((m) => m.acquisition.name).join(", ");
        const isOpen = p.key === open;
        return (
          <button
            key={p.key}
            type="button"
            className={`pack${p.members.some((m) => flagged.has(m.id)) ? " flagged" : ""}`}
            style={{ left: x, top: y, borderColor: rgb(p.members) }}
            aria-expanded={isOpen}
            aria-label={`${p.members.length} images packed here: ${names}`}
            title={names}
            onClick={() => onOpen(isOpen ? undefined : p.key)}
          >
            {p.members.length}
          </button>
        );
      })}
      {nodes.map(({ member: { acquisition: a, placement: p }, at }) => {
        const signal = signals.get(a.id);
        return (
          <button
            key={a.id}
            type="button"
            className="node"
            style={{ left: at[0], top: at[1], width: NODE, height: NODE, opacity: spread, borderColor: `rgb(${colourOf(a)})` }}
            aria-pressed={a.id === selected}
            aria-label={a.name}
            title={signal ? `${a.name}, ${signalLabel(signal)}` : a.name}
            tabIndex={spread === 1 ? 0 : -1}
            onClick={() => onSelect(a.id)}
          >
            {signal && a.shape ? (
              <Thumbnail url={previewUrl(base, a.id, signal)} shape={a.shape} affine={p.pixel_to_specimen ?? p.stage_pixel_to_specimen} fit="slice" label="" />
            ) : (
              <span>{a.name}</span>
            )}
          </button>
        );
      })}
    </div>
  );
}
