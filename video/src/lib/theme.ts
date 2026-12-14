import { Easing } from "remotion";

// The observer console's palette (dashboard/web/src/styles.css, direction "Seismograph"):
// navy ink, amber = outgoing, azure = incoming. Same fonts as the dashboard, loaded locally.
export const C = {
  ink: "#0d1321",
  ink2: "#0a0f1b",
  slate: "#182235",
  slate2: "#22304a",
  rule: "#33435f",
  chalk: "#e9eef6",
  mute: "#a3b1c7",
  dim: "#6f7f99",
  amber: "#ffb000",
  azure: "#4da8ff",
  alert: "#ff6b5a",
  ok: "#7fd6a4",
  sim: "#c4b5fd",
} as const;

export const F = {
  ui: '"B612", "Helvetica Neue", Arial, sans-serif',
  mono: '"B612 Mono", ui-monospace, Menlo, monospace',
  display: '"Barlow Condensed", "Arial Narrow", sans-serif',
  body: '"Barlow", "Helvetica Neue", Arial, sans-serif',
} as const;

export const EO = Easing.bezier(0.16, 1, 0.3, 1); // expo-out: entrances
export const EIO = Easing.bezier(0.65, 0, 0.35, 1); // in-out: moves
export const EI = Easing.bezier(0.7, 0, 0.84, 0); // in: exits

export const CLAMP = { extrapolateLeft: "clamp", extrapolateRight: "clamp" } as const;
