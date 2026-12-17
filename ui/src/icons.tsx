/**
 * Line icons on a 24 by 24 grid, drawn with the current text colour. Each one is a list of SVG paths, so an icon is a
 * plain constant and needs no package. Buttons that show only an icon carry an aria-label and a hover card
 * (`data-tip`, see Tooltips.tsx) that says what they do.
 */
export const ICONS = {
  eye: ["M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12Z", "M12 9a3 3 0 1 0 0 6 3 3 0 1 0 0-6Z"],
  eyeOff: ["M9.9 5.2A9.6 9.6 0 0 1 12 5c6.4 0 10 7 10 7a17 17 0 0 1-2.2 3.1", "M6.6 6.6C3.7 8.5 2 12 2 12s3.6 7 10 7a9.4 9.4 0 0 0 5.4-1.6", "M9.9 9.9a3 3 0 0 0 4.2 4.2", "M2 2l20 20"],
  invert: ["M7 4 3 8l4 4", "M3 8h14", "M17 12l4 4-4 4", "M21 16H7"],
  solved: ["M12 3v4", "M12 17v4", "M3 12h4", "M17 12h4", "M12 9a3 3 0 1 0 0 6 3 3 0 1 0 0-6Z"],
  stage: ["M4 20h16", "M6 20v-4h12v4", "M9 16V9h6v7", "M12 9V4", "M9 4h6"],
  uncertainty: ["M12 4a8 8 0 1 0 0 16 8 8 0 1 0 0-16Z", "M12 11a1 1 0 1 0 0 2 1 1 0 1 0 0-2Z"],
  matches: ["M6 6a2 2 0 1 0 0 .1", "M18 18a2 2 0 1 0 0 .1", "M18 6a2 2 0 1 0 0 .1", "M7.5 7.5l9 9", "M8 6h8"],
  coverage: ["M3 3h7v7H3Z", "M14 3h7v7h-7Z", "M3 14h7v7H3Z", "M14 14h7v7h-7Z"],
  packs: ["M12 3a9 9 0 1 0 0 18a9 9 0 1 0 0-18Z", "M9 7.5a2 2 0 1 0 0 4a2 2 0 1 0 0-4Z", "M15 12.5a2 2 0 1 0 0 4a2 2 0 1 0 0-4Z"],
  stack: ["M12 3 2 8l10 5 10-5-10-5Z", "M2 12l10 5 10-5", "M2 16l10 5 10-5"],
  overview: ["M3 9V3h6", "M21 9V3h-6", "M3 15v6h6", "M21 15v6h-6"],
  target: ["M12 2v4", "M12 18v4", "M2 12h4", "M18 12h4", "M12 7a5 5 0 1 0 0 10 5 5 0 1 0 0-10Z"],
  contrast: ["M12 3a9 9 0 1 0 0 18 9 9 0 1 0 0-18Z", "M12 3v18", "M12 3a9 9 0 0 1 0 18Z"],
  general: ["M4 6h16", "M4 12h16", "M4 18h10"],
  registration: ["M8 3H3v5", "M16 3h5v5", "M8 21H3v-5", "M16 21h5v-5", "M9 9h6v6H9Z"],
  focus: ["M12 3a9 9 0 1 0 0 18 9 9 0 1 0 0-18Z", "M12 8a4 4 0 1 0 0 8 4 4 0 1 0 0-8Z", "M12 11.5v1"],
  log: ["M12 7v5l3 3", "M12 3a9 9 0 1 0 0 18 9 9 0 1 0 0-18Z"],
  search: ["M11 4a7 7 0 1 0 0 14 7 7 0 1 0 0-14Z", "M20 20l-4-4"],
  command: ["M9 6a3 3 0 1 0-3 3h12a3 3 0 1 0-3-3v12a3 3 0 1 0 3-3H6a3 3 0 1 0 3 3Z"],
  keyboard: ["M3 6h18v12H3Z", "M7 10h.01", "M11 10h.01", "M15 10h.01", "M7 14h10"],
  panel: ["M3 4h18v16H3Z", "M15 4v16"],
  panelClosed: ["M3 4h18v16H3Z", "M15 4v16", "M10 10l2 2-2 2"],
  download: ["M12 3v12", "M7 10l5 5 5-5", "M4 20h16"],
  open: ["M15 3h6v6", "M21 3l-8 8", "M19 14v6H4V5h6"],
  copy: ["M9 9h11v11H9Z", "M5 15H4V4h11v1"],
  comment: ["M4 5h16v11H9l-5 4Z"],
  pin: ["M12 21s-7-6.2-7-12a7 7 0 0 1 14 0c0 5.8-7 12-7 12Z", "M12 7a2 2 0 1 0 0 4 2 2 0 1 0 0-4Z"],
  solo: ["M12 8a4 4 0 1 0 0 8 4 4 0 1 0 0-8Z", "M3 3l3 3", "M21 3l-3 3", "M3 21l3-3", "M21 21l-3-3"],
  select: ["M5 3l14 8-6 2-2 6Z"],
  close: ["M6 6l12 12", "M18 6 6 18"],
  plus: ["M12 5v14", "M5 12h14"],
  minus: ["M5 12h14"],
  filter: ["M3 5h18l-7 8v6l-4 2v-8Z"],
  next: ["M9 6l6 6-6 6"],
  prev: ["M15 6l-6 6 6 6"],
  up: ["M12 19V5", "M6 11l6-6 6 6"],
  play: ["M8 5.5v13l10.5-6.5Z"],
  pause: ["M8.5 5v14", "M15.5 5v14"],
  ruler: ["M3 17 17 3l4 4L7 21Z", "M7 13l2 2", "M10 10l2 2", "M13 7l2 2"],
  grid: ["M4 4h16v16H4Z", "M4 12h16", "M12 4v16"],
  magnify: ["M10 4a6 6 0 1 0 0 12 6 6 0 1 0 0-12Z", "M20 20l-5.6-5.6", "M10 7.5v5", "M7.5 10h5"],
  live: ["M4 4h16v16H4Z", "M12 9a3 3 0 1 0 0 6 3 3 0 1 0 0-6Z", "M12 4v3", "M12 17v3", "M4 12h3", "M17 12h3"],
  sun: ["M12 8a4 4 0 1 0 0 8 4 4 0 1 0 0-8Z", "M12 2v2", "M12 20v2", "M4.9 4.9l1.4 1.4", "M17.7 17.7l1.4 1.4", "M2 12h2", "M20 12h2", "M4.9 19.1l1.4-1.4", "M17.7 6.3l1.4-1.4"],
  camera: ["M4 7h4l2-3h4l2 3h4v13H4Z", "M12 10a3.5 3.5 0 1 0 0 7 3.5 3.5 0 1 0 0-7Z"],
  sliders: ["M4 6h10", "M18 6h2", "M16 4v4", "M4 12h4", "M12 12h8", "M10 10v4", "M4 18h12", "M20 18h0", "M18 16v4"],
  recent: ["M3 12a9 9 0 1 0 3-6.7", "M3 4v4h4", "M12 8v4l3 2"],
} satisfies Record<string, string[]>;

export type IconName = keyof typeof ICONS;

export function Icon({ name, size = 16 }: { name: IconName; size?: number }) {
  return (
    <svg className="icon" width={size} height={size} viewBox="0 0 24 24" aria-hidden="true">
      {ICONS[name].map((d) => <path key={d} d={d} />)}
    </svg>
  );
}

/** The key shown for a shortcut: ⌘ on a Mac, Ctrl elsewhere. */
export const MOD = typeof navigator !== "undefined" && /Mac|iPhone|iPad/.test(navigator.platform) ? "⌘" : "Ctrl";

/** Keys in a shortcut, drawn as key caps. */
export function Keys({ keys }: { keys: string }) {
  return (
    <span className="keys">
      {keys.split(" ").map((k) => <kbd key={k}>{k}</kbd>)}
    </span>
  );
}
