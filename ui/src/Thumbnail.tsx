import type { Placement } from "./records";

type Affine = NonNullable<Placement["pixel_to_specimen"]>;

interface Props {
  url: string;
  /** Image columns and rows */
  shape: [number, number];
  /** How the map draws this image; without it the image is shown as recorded */
  affine?: Affine | null;
  /** "meet" shows all of it, "slice" fills the box */
  fit?: "meet" | "slice";
  label: string;
}

/** An image turned the way the map draws it: the placement's rotation and mirroring, without its scale. */
export function Thumbnail({ url, shape: [w, h], affine, fit = "meet", label }: Props) {
  const [[a, b], [c, d]] = affine ?? [[1, 0], [0, -1]];
  const s = Math.sqrt(Math.abs(a * d - b * c)) || 1;
  // The map's y points up and the screen's down, so the second row changes sign.
  const m = [a / s, -c / s, b / s, -d / s];
  const xs = [0, w, w, 0].map((x, k) => m[0]! * x + m[2]! * [0, 0, h, h][k]!);
  const ys = [0, w, w, 0].map((x, k) => m[1]! * x + m[3]! * [0, 0, h, h][k]!);
  const [x0, y0] = [Math.min(...xs), Math.min(...ys)];
  return (
    <svg
      className="thumbnail"
      viewBox={`${x0} ${y0} ${Math.max(...xs) - x0} ${Math.max(...ys) - y0}`}
      preserveAspectRatio={`xMidYMid ${fit}`}
      role="img"
      aria-label={label}
    >
      <image href={url} width={w} height={h} preserveAspectRatio="none" transform={`matrix(${m.join(" ")} 0 0)`} />
    </svg>
  );
}
