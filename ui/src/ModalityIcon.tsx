import { COLOURS, MODALITY_NAMES } from "./colours";
import type { Acquisition } from "./records";
import "./modality.css";

type Modality = Acquisition["modality"];

// Raster lines, X-ray peaks, a loss edge, stacked frames and diffraction spots.
const glyphs: Record<Modality, string> = {
  stem_image: "M3 3H17V17H3Z M6 7H14 M6 10H14 M6 13H14",
  eds: "M2 16H5L7 3L9 16H12L14 8L16 16H18",
  eels: "M2 6Q4 13 9 14L10 4Q12 12 18 14",
  "4dstem": "M2 7H13V18H2Z M5 4H16V15 M8 1H19V12",
  diffraction: "M10 2v2 M10 16v2 M2 10h2 M16 10h2 M10 8a2 2 0 1 0 0 4a2 2 0 1 0 0-4Z",
};

export function ModalityIcon({ modality, label = MODALITY_NAMES[modality] }: { modality: Modality; label?: string }) {
  return (
    <svg className="modality" role="img" aria-label={label} viewBox="0 0 20 20" stroke={`rgb(${COLOURS[modality]})`}>
      <title>{label}</title>
      <path d={glyphs[modality]} />
    </svg>
  );
}
