import type { Acquisition } from "./records";

export type Kind = Acquisition["modality"];

/** One shape per kind of acquisition, in a 16 by 16 box, so kinds differ by more than colour. */
const SHAPES: { [K in Kind]: string } = {
  stem_image: "M2 8a6 6 0 1 0 12 0a6 6 0 1 0 -12 0Z",
  eds: "M2.5 2.5h11v11h-11Z",
  eels: "M8 1l7 7-7 7-7-7Z",
  "4dstem": "M8 1.5l7 12.5h-14Z",
  diffraction: "M5.5 1.5h5v4h4v5h-4v4h-5v-4h-4v-5h4Z",
};

const svg = (kind: Kind, filled: boolean) =>
  `<svg xmlns="http://www.w3.org/2000/svg" width="48" height="48" viewBox="0 0 16 16"><path d="${SHAPES[kind]}" ` +
  (filled ? `fill="#fff"/>` : `fill="none" stroke="#fff" stroke-width="1.6" stroke-linejoin="round"/>`) +
  `</svg>`;

/** A deck.gl mask icon of a kind's shape, filled or as an outline, to be coloured by the layer. */
export function icon(kind: Kind, filled: boolean) {
  const id = `${kind}-${filled ? "filled" : "outline"}`;
  return { id, url: `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg(kind, filled))}`, width: 48, height: 48, mask: true };
}

export function Shape({ kind, colour, size = 12, label }: { label?: string; kind: Kind; colour: [number, number, number]; size?: number }) {
  return (
    <svg className="shape" width={size} height={size} viewBox="0 0 16 16" role={label ? "img" : undefined} aria-label={label} aria-hidden={!label}>
      {label && <title>{label}</title>}
      <path d={SHAPES[kind]} fill={`rgb(${colour})`} />
    </svg>
  );
}
