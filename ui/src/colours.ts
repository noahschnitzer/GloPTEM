import type { Acquisition } from "./records";

export const COLOURS: { [M in Acquisition["modality"]]: [number, number, number] } = {
  stem_image: [86, 180, 233],
  eds: [0, 158, 115],
  eels: [230, 159, 0],
  "4dstem": [204, 121, 167],
  diffraction: [240, 228, 66],
};

export const MODALITY_NAMES: { [M in Acquisition["modality"]]: string } = {
  stem_image: "STEM image",
  eds: "EDS",
  eels: "EELS",
  "4dstem": "4D-STEM",
  diffraction: "Diffraction",
};
